# eval/run_hit3.py
"""可复现的检索评测：只读Qdrant，调用真实查询Embedding，不调用回答LLM或切分程序。

原脚本及学习注释完整保留在 legacy/；方法、指标边界及复现命令见 README.md。
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import random
import statistics
import sys
import time
from types import SimpleNamespace
import unicodedata
from pydantic import BaseModel

# 确保能正确 import 到 src 下的 gba_policy 模块
BACK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACK_DIR / "src"))
from gba_policy.text_normalize import OPENCC_CONFIG, normalize_for_query, to_simplified  # noqa: E402


def normalized(text):
    """只统一Unicode兼容字符和空白，不删除数字/否定词，不用模糊相似度给命中放水。

    2026-11-17：入库侧已把检索文本繁转简（020 澳门原文为繁体），因此比对引文时
    必须使用同一个 to_simplified()，否则繁体引文会匹配不到简体块。这是让两侧
    使用同一把尺子，不改变任何命中判定标准。
    """
    return "".join(unicodedata.normalize("NFKC", to_simplified(text)).split())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_dataset(path, raw_dir):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 2:
        raise ValueError("需要v2证据题库，旧expected_chunk_id题库仅保留作学习档案。")
    cases = data["cases"]
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("题号重复")
    if len({c["query"] for c in cases}) != len(cases):
        raise ValueError("重复问题会虚增样本量")
    splits = defaultdict(set)
    for c in cases:
        splits[c["intent_id"]].add(c["split"])
        if bool(c["evidence"]) != c["answerable"]:
            raise ValueError(f"{c['id']}的可回答标注与证据不一致")
        for group in c["evidence"]:
            if not group["alternatives"]:
                raise ValueError("证据组不能没有替代来源")
            for alt in group["alternatives"]:
                name = alt["source_file"]
                if Path(name).name != name:
                    raise ValueError("来源必须是raw目录下的文件名")
                raw = (raw_dir / name).read_text(encoding="utf-8")
                if not alt["quote"].strip() or normalized(alt["quote"]) not in normalized(raw):
                    raise ValueError(f"{c['id']}引文在{name}原文中不存在；不能继续计算成绩")
    if any(len(v) != 1 for v in splits.values()):
        raise ValueError("同一意图的不同问法不能跨dev/test")
    actual = {p.name: sha(p.read_bytes()) for p in sorted(raw_dir.glob("*.txt"))}
    if actual != data["raw_file_sha256"]:
        raise ValueError("原文已变化，请复核题库及哈希后再评测，不自动沿用旧标注")
    return data


def read_snapshot(client, collection):
    points, offset = [], None
    while True:
        batch, offset = client.scroll(collection_name=collection, limit=256,
                                      offset=offset, with_payload=True, with_vectors=False)
        points.extend({"id": str(p.id), "payload": p.payload or {}} for p in batch)
        if offset is None:
            break
    return sorted(points, key=lambda p: p["id"])


def groups_for(case, payload):
    """文档正确且该片段包含原文证据才算相关；同一事实的等价来源可以OR命中。"""
    text = normalized(payload.get("text", ""))
    return {i for i, group in enumerate(case["evidence"])
            if any(payload.get("source") == a["source_file"]
                   and normalized(a["quote"]) in text for a in group["alternatives"])}


def gold_audit(cases, points):
    result = {}
    for c in cases:
        if not c["answerable"]:
            continue
        per_group = [[] for _ in c["evidence"]]
        for p in points:
            for g in groups_for(c, p["payload"]):
                per_group[g].append(p["payload"].get("chunk_id", p["id"]))
        result[c["id"]] = {"matching_chunk_ids_by_group": per_group,
                           "all_evidence_representable": all(per_group)}
    return result


def grade(case, hits):
    hits = hits[:3]
    if not case["answerable"]:
        return {"returned_any": bool(hits), "returned_count": len(hits)}
    relevant_files = {a["source_file"] for g in case["evidence"] for a in g["alternatives"]}
    covered, ranks = set(), []
    for rank, hit in enumerate(hits, 1):
        groups = groups_for(case, hit["payload"])
        covered.update(groups)
        if groups:
            ranks.append(rank)
    return {"hit_at_1": int(1 in ranks), "hit_at_3": int(bool(ranks)),
            "mrr_at_3": 1 / ranks[0] if ranks else 0.0,
            "evidence_coverage_at_3": len(covered) / len(case["evidence"]),
            "all_evidence_at_3": int(len(covered) == len(case["evidence"])),
            "document_hit_at_3": int(any(h["payload"].get("source") in relevant_files for h in hits)),
            "first_evidence_rank": ranks[0] if ranks else None,
            "covered_groups": sorted(covered)}


def interval(values_by_intent, seed=20261115):
    """按事实意图分组bootstrap，避免把同一事实的两种问法当独立样本。"""
    values = [statistics.mean(v) for v in values_by_intent.values()]
    if not values:
        return None
    rng = random.Random(seed)
    samples = sorted(statistics.mean(rng.choices(values, k=len(values))) for _ in range(2000))
    return [samples[49], samples[1949]]


METRICS = ["hit_at_1", "hit_at_3", "mrr_at_3", "evidence_coverage_at_3",
           "all_evidence_at_3", "document_hit_at_3"]


def aggregate(rows):
    positive = [r for r in rows if r["answerable"]]
    negative = [r for r in rows if not r["answerable"]]
    summary = {"positive_n": len(positive), "negative_n": len(negative),
               "errors": sum(bool(r.get("error")) for r in rows),
               "positive_errors": sum(bool(r.get("error")) for r in positive)}
    for metric in METRICS:
        # 失败不移出总分母，计0；同时单列error，不能把调用失败伪装成语义不相关。
        summary[metric] = statistics.mean(r.get("grade", {}).get(metric, 0) for r in positive) if positive else None
    clusters = defaultdict(list)
    for r in positive:
        clusters[r["intent_id"]].append(r.get("grade", {}).get("hit_at_3", 0))
    summary["hit_at_3_cluster_bootstrap_95ci"] = interval(clusters)
    valid_neg = [r for r in negative if not r.get("error")]
    summary["negative_nonempty_rate"] = statistics.mean(r["grade"]["returned_any"] for r in valid_neg) if valid_neg else None
    summary["negative_completed_n"] = len(valid_neg)
    return summary


def safe_error(error):
    # 不把API Key、请求headers、连接串或完整远端响应写进论文附件。
    value = {"type": type(error).__name__}
    status = getattr(error, "status_code", None)
    if status is not None:
        value["status_code"] = status
    return value


class RecordingQdrant:
    """仍执行生产retrieve_policy的查询；这里只额外留存实际分数、原文和查询参数。"""
    def __init__(self, client):
        self.client, self.points, self.request = client, [], None

    def query_points(self, **kwargs):
        # 只转换日志副本。实际传给Qdrant的Filter等SDK对象保持不变，不用str()丢掉过滤结构。
        self.request = {k: v.model_dump(mode="json") if isinstance(v, BaseModel) else v
                        for k, v in kwargs.items() if k not in {"query", "prefetch"}}
        self.request["prefetch_limits"] = [p.limit for p in kwargs.get("prefetch", [])]
        response = self.client.query_points(**kwargs)
        self.points = response.points
        return response


def load_cached_vectors(path, cases, signature, dimension):
    """显式指定的缓存只读使用；不匹配或缺向量就报错，不自动补调Embedding。"""
    cache = json.loads(path.read_text(encoding="utf-8"))
    if cache.get("signature") != signature:
        raise ValueError("Embedding缓存的服务地址、模型或维度不匹配；未请求新的Embedding。")
    vectors = cache.get("vectors", {})
    selected = {}
    for case in cases:
        query = normalize_for_query(case["query"])
        vector = vectors.get(query)
        if not isinstance(vector, list) or len(vector) != dimension:
            raise ValueError(f"Embedding缓存缺少{case['id']}的完整向量或维度错误；未请求新的Embedding。")
        selected[query] = vector
    return selected


def prepare_vectors(rag, cases, cache_path, signature):
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"signature": signature, "vectors": {}}
    if cache["signature"] != signature:
        raise ValueError("Embedding缓存配置不匹配，请使用新的输出目录")
    queries = dict.fromkeys(normalize_for_query(c["query"]) for c in cases)
    missing = [query for query in queries if query not in cache["vectors"]]
    errors = {}
    original = rag.embed_client
    for start in range(0, len(missing), 10):
        batch = missing[start:start+10]
        try:
            # 与入库侧保持相同的模型、默认维度和input语义；批次上限沿用10。
            response = original.with_options(timeout=60, max_retries=0).embeddings.create(model=rag.EMBEDDING_MODEL, input=batch)
            ordered = sorted(response.data, key=lambda x: x.index)
            if len(ordered) != len(batch) or [x.index for x in ordered] != list(range(len(batch))):
                raise ValueError("Embedding返回数量或index不正确")
            for q, d in zip(batch, ordered):
                cache["vectors"][q] = d.embedding
            dump(cache_path, cache)
        except Exception as exc:
            for q in batch:
                errors[q] = safe_error(exc)
        print(f"Embedding准备 {min(start+10,len(missing))}/{len(missing)}", flush=True)
    return cache["vectors"], errors


def markdown_report(manifest, summary, rows, audit):
    lines = ["# 检索评测实测报告", "", f"时间：{manifest['started_at']}",
             f"集合：{manifest['collection']}；{manifest['point_count']}个片段；{manifest['document_count']}份文件。", "",
             "## 指标（按题库split分组，all为全量）", "",
             "| 范围 | 模式 | 正例数 | Hit@1 | Hit@3 | MRR@3 | 证据覆盖@3 | 全证据@3 | 文件命中@3 | 错误数 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for scope, profiles in summary.items():
        for profile, scores in profiles.items():
            metrics = [f"{scores[m]:.4f}" if scores[m] is not None else "—" for m in METRICS]
            lines.append(f"| {scope} | {profile} | {scores['positive_n']} | " + " | ".join(metrics) + f" | {scores['errors']} |")
    lines += ["", "## 解释边界", "",
              "- 题目为依据政策原文编写的模拟咨询，不是真实用户日志；尚未经独立领域专家复核。分数是对暂定引文标注的实测，不能包装为已认证的系统语义准确率。",
              "- Hit@3：前三个片段至少包含一个已标注证据组；全证据@3：所有必需证据组均被覆盖。跨文档问题只命中一半时，Hit可能为1，全证据仍为0。",
              "- 文件命中仅为定位诊断，不等于召回了答案。引文判定严格，未列出的等价表述或来源可能导致保守漏判；失败样本需人工审查。",
              "- 按intent_id分组统计；dev用于开发选择，test与跨文diagnostic分别列出。旧题已用于迭代，不再宣称为严格未见测试集；具体编写和划分口径见本次冻结dataset.json。",
              f"- dense为无阈值排名基线（余弦最低-1）；hybrid为dense+sparse的{manifest['hybrid_fusion'].upper()}融合；dense_default仅作dense阈值{manifest['profiles']['dense_default']['threshold']}诊断，不代表应用默认模式。融合分数和余弦分数不能直接比较。",
              f"- 应用默认模式为{manifest['default_retrieval_mode']}；top_k固定{manifest['top_k']}，hybrid预取每路{manifest['hybrid_prefetch_per_route']}条。配置与生产检索共用常量，候选融合后返回top_k。",
              "- 边界题这里只测是否返回资料，不是模型拒答成绩。审批进度、未来标准、条件不足类问题即使召回相关政策，也应由回答层解释限制或澄清；需另按expected_behavior检查生成输出。本脚本不调用回答LLM或Agent。",
              "- 同题三种模式共享实际API生成的查询向量，减少API漂移和费用；计时不含已缓存的Embedding，不能当端到端问答时延。",
              "- 当前配置的Embedding名称不能证明历史入库时使用的模型版本；未发现入库向量模型清单，版本溯源存在限制。原始快照不含向量。", "",
              "## 边界题检索诊断（非模型拒答成绩）", "", "| 范围 | 模式 | 已完成边界题 | 非空召回率 |", "|---|---|---:|---:|"]
    for scope, profiles in summary.items():
        for profile, scores in profiles.items():
            rate=scores['negative_nonempty_rate']
            lines.append(f"| {scope} | {profile} | {scores['negative_completed_n']} | {rate:.4f} |" if rate is not None else f"| {scope} | {profile} | 0 | — |")
    missing=[id for id,d in audit.items() if not d['all_evidence_representable']]
    lines += ["", "## 证据及失败定位", "", f"全索引中无法找到完整已标注引文的题号：{', '.join(missing) if missing else '无'}。这些题不从分母剔除。", "",
              "| 模式 | 题号 | 原因 | 问题 | 实际前三文件 |", "|---|---|---|---|---|"]
    for r in rows:
        if not r['answerable'] or (not r.get('error') and r['grade']['all_evidence_at_3'] and r['grade']['hit_at_1']):
            continue
        if r.get('error'): reason='调用错误'
        elif not audit[r['id']]['all_evidence_representable']:reason='标注引文未被完整片段表示，需查分块/标注'
        elif not r['grade']['document_hit_at_3']:reason='未召回目标文件'
        elif not r['grade']['hit_at_3']:reason='文件命中但所需条款未召回'
        elif not r['grade']['all_evidence_at_3']:reason='多证据只召回部分'
        else:reason='前三覆盖证据，但首位未命中'
        sources=', '.join(h['payload'].get('source','?') for h in r['hits'])
        lines.append(f"| {r['profile']} | {r['id']} | {reason} | {r['query'].replace('|','／')} | {sources} |")
    lines += ["", "完整原文、得分、命中证据组和错误见逐题JSONL；指标及置信区间见summary.json。不得只挑成功案例写入论文。", ""]
    return '\n'.join(lines)


def run_eval(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',type=Path,default=Path(__file__).with_name('eval_queries.json'))
    parser.add_argument('--back-dir',type=Path,default=BACK_DIR,help='默认自动定位BACK目录；用于在隔离草稿中只读评测')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--validate-only',action='store_true')
    parser.add_argument('--check-files',action='store_true',help='只校验本地原文、元数据、题库引文及评测哈希，不连接数据库或模型')
    parser.add_argument('--embedding-cache',type=Path,help='只读复用指定查询Embedding缓存；配置不匹配或缺向量时停止，不补调API')
    args=parser.parse_args(argv)
    back=args.back_dir.resolve()
    sys.path.insert(0,str(back/'src'))
    dataset=load_dataset(args.dataset,back/'data/raw')
    from gba_policy.corpus import validate_corpus_files
    metadata=validate_corpus_files(back)
    cases=dataset['cases']
    if args.check_files:
        print(f"本地资料核对通过：{len(metadata)}份原文，{len(cases)}问；未连接模型或向量库。",flush=True)
        return 0
    output=args.output or Path(__file__).parent/'results'/datetime.now().strftime('%Y%m%d-%H%M%S')
    output.mkdir(parents=True,exist_ok=True)
    # 不覆盖已有实测结果；必须新建目录，避免新旧分数混写。
    if (output/'manifest.json').exists():raise ValueError('输出目录已有评测，请指定新目录')
    from gba_policy.services import rag
    from gba_policy.config import EMBEDDING_DIM
    original_embed,original_qdrant=rag.embed_client,rag.qdrant
    try:
        info=original_qdrant.get_collection(rag.COLLECTION_NAME)
        points=read_snapshot(original_qdrant,rag.COLLECTION_NAME)
        snapshot=json.dumps(points,ensure_ascii=False,sort_keys=True).encode()
        (output/'index_payload_snapshot.json').write_bytes(snapshot)
        vectors=info.config.params.vectors
        if 'dense' not in vectors or vectors['dense'].size != EMBEDDING_DIM:
            raise ValueError('集合dense维度与配置不同，不能评测')
        expected={m['document_id'] for m in metadata.values()}
        actual={p['payload'].get('document_id') for p in points}
        if actual != expected:raise ValueError(f'集合文档与当前metadata不一致：缺{sorted(expected-actual)}，多{sorted(actual-expected)}')
        audit=gold_audit(cases,points)
        dump(output/'gold_audit.json',audit)
        manifest={'started_at':datetime.now(timezone.utc).isoformat(),'collection':rag.COLLECTION_NAME,
                  'corpus_id':dataset.get('corpus_id'),'dataset_version':dataset['dataset_version'],
                  'point_count':len(points),'document_count':len(actual),'dataset_sha256':sha(args.dataset.read_bytes()),
                  'payload_snapshot_sha256':sha(snapshot),'rag_code_sha256':sha(Path(rag.__file__).read_bytes()),
                  'ingest_code_sha256':sha((back/'src/gba_policy/scripts/ingest.py').read_bytes()),
                  'runner_sha256':sha(Path(__file__).read_bytes()),'embedding_model':rag.EMBEDDING_MODEL,
                  'text_normalize_code_sha256':sha((back/'src/gba_policy/text_normalize.py').read_bytes()),
                  'opencc_config':OPENCC_CONFIG,
                  'embedding_dimension':EMBEDDING_DIM,'top_k':3,'hybrid_prefetch_per_route':rag.CANDIDATE_POOL,
                  'hybrid_fusion':rag.HYBRID_FUSION.value,'default_retrieval_mode':rag.DEFAULT_RETRIEVAL_MODE,
                  'profiles':{'dense':{'mode':'dense','threshold':-1.0},'hybrid':{'mode':'hybrid','threshold':None},'dense_default':{'mode':'dense','threshold':rag.DEFAULT_SCORE_THRESHOLD}},
                  'package_versions':{n:importlib.metadata.version(n) for n in ['qdrant-client','fastembed','openai','jieba','opencc']},
                  'annotation_status':dataset['annotation_status'],'python':sys.version,'validated_only':args.validate_only}
        dump(output/'manifest.json',manifest)
        dump(output/'dataset.json',dataset)
        if args.validate_only:
            print(f"题库校验完成：{len(cases)}问；未匹配完整证据的正例{sum(not d['all_evidence_representable'] for d in audit.values())}问",flush=True)
            return 0
        signature=sha(json.dumps({'base_url':str(original_embed.base_url),'model':rag.EMBEDDING_MODEL,'dim':EMBEDDING_DIM},sort_keys=True).encode())
        if args.embedding_cache:
            query_vectors=load_cached_vectors(args.embedding_cache,cases,signature,EMBEDDING_DIM)
            embedding_errors={}
            if args.embedding_cache.resolve() != (output/'query_vectors.json').resolve():
                dump(output/'query_vectors.json',{'signature':signature,'vectors':query_vectors})
            manifest['embedding_cache_sha256']=sha(args.embedding_cache.read_bytes())
            dump(output/'manifest.json',manifest)
            print(f"只读复用Embedding缓存：{len(query_vectors)}条；不请求Embedding API。",flush=True)
        else:
            query_vectors,embedding_errors=prepare_vectors(rag,cases,output/'query_vectors.json',signature)
        recorder=RecordingQdrant(original_qdrant);rag.qdrant=recorder
        def cached_embedding(*,model,input):
            if model!=rag.EMBEDDING_MODEL or not isinstance(input,str):raise ValueError('检索Embedding调用语义发生变化')
            vec=query_vectors[input]
            if len(vec)!=EMBEDDING_DIM:raise ValueError('查询向量维度错误')
            return SimpleNamespace(data=[SimpleNamespace(embedding=vec)])
        rag.embed_client=SimpleNamespace(embeddings=SimpleNamespace(create=cached_embedding))
        rows=[]
        with (output/'per_query.jsonl').open('w',encoding='utf-8') as log:
            for case in cases:
                # 轮换模式执行顺序，避免把缓存预热固定归于某一种检索。
                profiles=list(manifest['profiles']);shift=len(rows)//3%3;profiles=profiles[shift:]+profiles[:shift]
                for profile in profiles:
                    row={k:case[k] for k in ['id','intent_id','split','topic','style','query','answerable']}
                    row['retrieval_query']=normalize_for_query(case['query'])
                    row.update(profile=profile,hits=[])
                    started=time.perf_counter()
                    try:
                        if row['retrieval_query'] in embedding_errors:
                            row['error']=dict(embedding_errors[row['retrieval_query']],stage='embedding')
                        else:
                            cfg=manifest['profiles'][profile];recorder.points=[]
                            result=rag.retrieve_policy(case['query'],top_k=3,mode=cfg['mode'],score_threshold=cfg['threshold'])
                            rows_by_id={p.payload.get('chunk_id',str(p.id)):p for p in recorder.points}
                            for src in result['sources']:
                                p=rows_by_id[src.chunk_id]
                                row['hits'].append({'id':str(p.id),'score':p.score,'payload':p.payload,'matched_evidence_groups':sorted(groups_for(case,p.payload))})
                            row['query_parameters']=recorder.request
                            row['grade']=grade(case,row['hits'])
                    except Exception as exc:row['error']=dict(safe_error(exc),stage='retrieval')
                    row['retrieval_ms']=round((time.perf_counter()-started)*1000,3)
                    rows.append(row);log.write(json.dumps(row,ensure_ascii=False)+'\n');log.flush()
                print(f"{len(rows)//3}/{len(cases)} {case['id']} "+' '.join(f"{r['profile']}:{'ERROR' if r.get('error') else r['grade'].get('hit_at_3','NEG')}" for r in rows[-3:]),flush=True)
        # 检测运行过程中集合payload变化，避免把两次入库的结果混成一个实验。
        after=read_snapshot(original_qdrant,rag.COLLECTION_NAME)
        if sha(json.dumps(after,ensure_ascii=False,sort_keys=True).encode()) != manifest['payload_snapshot_sha256']:
            manifest['index_changed_during_run']=True
        else:manifest['index_changed_during_run']=False
        manifest['finished_at']=datetime.now(timezone.utc).isoformat();dump(output/'manifest.json',manifest)
        summary={scope:{profile:aggregate([r for r in rows if r['profile']==profile and (scope=='all' or r['split']==scope)]) for profile in manifest['profiles']} for scope in ['test','dev','diagnostic','all']}
        dump(output/'summary.json',summary)
        (output/'report.md').write_text(markdown_report(manifest,summary,rows,audit),encoding='utf-8')
        # CSV方便人工复核/论文统计，完整证据仍以JSONL为准。
        import csv
        with (output/'per_query.csv').open('w',encoding='utf-8-sig',newline='') as f:
            cols=['id','intent_id','split','profile','topic','style','query','answerable',*METRICS,'error']
            writer=csv.DictWriter(f,fieldnames=cols);writer.writeheader()
            for r in rows:writer.writerow({k:r.get(k,r.get('grade',{}).get(k,'')) for k in cols})
        print(json.dumps({'output':str(output),'test':summary['test'],'index_changed':manifest['index_changed_during_run']},ensure_ascii=False),flush=True)
        return 2 if any(r.get('error') for r in rows) or manifest['index_changed_during_run'] else 0
    finally:
        rag.embed_client,rag.qdrant=original_embed,original_qdrant
        rag.close_rag_clients()


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(run_eval())
