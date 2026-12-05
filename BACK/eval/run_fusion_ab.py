# eval/run_fusion_ab.py
"""融合方式 A/B/C 对照：dense-only / 等权 RRF / DBSF。

只读 Qdrant + 调用真实查询 Embedding，不使用回答 LLM，不改动生产代码。
判定口径完全复用 run_hit3.py 的 grade()/groups_for()，保证与主评测可比。

用法：
    cd BACK && ./.venv/Scripts/python.exe -B eval/run_fusion_ab.py
    cd BACK && ./.venv/Scripts/python.exe -B eval/run_fusion_ab.py --prefetch 20
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

BACK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACK_DIR / "src"))
sys.path.insert(0, str(BACK_DIR / "eval"))

from qdrant_client.http import models as qm  # noqa: E402

from gba_policy.services import rag  # noqa: E402
from run_hit3 import grade  # noqa: E402

CASES_PATH = BACK_DIR / "eval" / "eval_queries.json"
VEC_CACHE = BACK_DIR / "eval" / "results" / ".query_vectors.json"
STATUS_FILTER = qm.Filter(must=[
    qm.FieldCondition(key="status", match=qm.MatchValue(value="现行")),
])
MODES = ("dense", "rrf", "dbsf")
BATCH = 10  # 与 ingest 侧一致：部分兼容 OpenAI 协议的 Embedding 服务单次上限 10 条


def embed_queries(queries: list[str]) -> dict[str, list[float]]:
    """批量取查询向量并落盘缓存，重跑对照实验时不再消耗 API。"""
    cache = json.loads(VEC_CACHE.read_text(encoding="utf-8")) if VEC_CACHE.exists() else {}
    todo = [q for q in dict.fromkeys(queries) if q not in cache]
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        resp = rag.embed_client.embeddings.create(model=rag.EMBEDDING_MODEL, input=batch)
        for q, item in zip(batch, resp.data):
            cache[q] = item.embedding
        print(f"  embedding {min(i + BATCH, len(todo))}/{len(todo)}", flush=True)
    VEC_CACHE.parent.mkdir(parents=True, exist_ok=True)
    VEC_CACHE.write_text(json.dumps(cache), encoding="utf-8")
    return cache


def sparse_of(query: str):
    return list(rag.sparse_model.embed([rag._tokenize_for_bm25(query)]))[0]


def search(mode: str, dense_vec, sparse_vec, top_k: int, prefetch_n: int):
    """三种融合方式共用同一组候选：两路各取 prefetch_n，再融合取 top_k。"""
    if mode == "dense":
        # 与主评测 dense profile 一致：threshold=-1.0，即不做阈值过滤
        return rag.qdrant.query_points(
            collection_name=rag.COLLECTION_NAME,
            query=dense_vec,
            using="dense",
            query_filter=STATUS_FILTER,
            limit=top_k,
            score_threshold=-1.0,
        ).points
    fusion = qm.Fusion.RRF if mode == "rrf" else qm.Fusion.DBSF
    return rag.qdrant.query_points(
        collection_name=rag.COLLECTION_NAME,
        prefetch=[
            qm.Prefetch(query=dense_vec, using="dense", limit=prefetch_n),
            qm.Prefetch(
                query=qm.SparseVector(indices=sparse_vec.indices.tolist(),
                                      values=sparse_vec.values.tolist()),
                using="sparse", limit=prefetch_n,
            ),
        ],
        query=qm.FusionQuery(fusion=fusion),
        limit=top_k,
        query_filter=STATUS_FILTER,
    ).points


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefetch", type=int, default=9, help="每路候选数，主评测为 top_k*3=9")
    ap.add_argument("--top-k", type=int, default=3)
    args = ap.parse_args(argv)

    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    cases = [c for c in data["cases"] if c["answerable"]]
    print(f"题库 {data['dataset_version']}：{len(cases)} 道正例待评", flush=True)

    vectors = embed_queries([c["query"] for c in cases])

    rows = []
    for n, case in enumerate(cases, 1):
        dv = vectors[case["query"]]
        sv = sparse_of(case["query"])
        for mode in MODES:
            hits = search(mode, dv, sv, args.top_k, args.prefetch)
            g = grade(case, [{"payload": p.payload or {}} for p in hits])
            rows.append({"id": case["id"], "split": case["split"], "intent_id": case["intent_id"],
                         "mode": mode, "query": case["query"], **g})
        if n % 20 == 0:
            print(f"  {n}/{len(cases)}", flush=True)

    # ---- 汇总 ----
    print("\n" + "=" * 74)
    print(f"{'模式':<8}{'split':<8}{'Hit@1':>9}{'Hit@3':>9}{'MRR@3':>9}{'全证据':>9}{'文件命中':>10}")
    print("-" * 74)
    summary = {}
    for mode in MODES:
        for split in ("test", "dev", "all"):
            sel = [r for r in rows if r["mode"] == mode and (split == "all" or r["split"] == split)]
            if not sel:
                continue
            s = {
                "n": len(sel),
                "hit_at_1": mean([r["hit_at_1"] for r in sel]),
                "hit_at_3": mean([r["hit_at_3"] for r in sel]),
                "mrr_at_3": mean([r["mrr_at_3"] for r in sel]),
                "all_evidence_at_3": mean([r["all_evidence_at_3"] for r in sel]),
                "document_hit_at_3": mean([r["document_hit_at_3"] for r in sel]),
            }
            summary[f"{mode}/{split}"] = s
            print(f"{mode:<8}{split:<8}{s['hit_at_1']:>9.4f}{s['hit_at_3']:>9.4f}"
                  f"{s['mrr_at_3']:>9.4f}{s['all_evidence_at_3']:>9.4f}{s['document_hit_at_3']:>10.4f}")

    # ---- 逐题分歧 ----
    by_id = defaultdict(dict)
    for r in rows:
        by_id[r["id"]][r["mode"]] = r
    print("\n" + "=" * 74)
    print("逐题分歧（Hit@3 或 MRR 不同）")
    print("-" * 74)
    for qid, m in by_id.items():
        vals = {k: (v["hit_at_3"], round(v["mrr_at_3"], 3)) for k, v in m.items()}
        if len({v[0] for v in vals.values()}) > 1 or len({v[1] for v in vals.values()}) > 1:
            print(f"{qid:6}{m['rrf']['split']:<7}" + "  ".join(f"{k}={v[0]}/{v[1]:.2f}" for k, v in vals.items())
                  + f"  {m['rrf']['query'][:34]}")

    out = BACK_DIR / "eval" / "results" / "fusion_ab.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows,
                               "prefetch": args.prefetch, "top_k": args.top_k},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n明细已写入 {out.relative_to(BACK_DIR)}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
