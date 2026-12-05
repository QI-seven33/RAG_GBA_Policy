"""只校验评测器本身，不连接Embedding、Qdrant或回答模型。"""
import importlib.util
from pathlib import Path
import pytest
import json
import hashlib
from types import SimpleNamespace
from qdrant_client.http import models

spec=importlib.util.spec_from_file_location('policy_retrieval_eval',Path(__file__).resolve().parents[1]/'eval/run_hit3.py')
evaluation=importlib.util.module_from_spec(spec);spec.loader.exec_module(evaluation)


def case():
    return {'id':'T','intent_id':'F','answerable':True,'evidence':[
        {'alternatives':[{'source_file':'a.txt','quote':'每人奖励50万元'}]},
        {'alternatives':[{'source_file':'b.txt','quote':'有效期至2027年'}]},
    ]}


def hit(file,text):return {'payload':{'source':file,'text':text}}


def test_file_hit_is_not_evidence_hit():
    scores=evaluation.grade(case(),[hit('a.txt','本办法由人社局解释')])
    assert scores['document_hit_at_3']==1
    assert scores['hit_at_3']==0 and scores['all_evidence_at_3']==0


def test_same_sentence_in_wrong_city_document_not_credit():
    scores=evaluation.grade(case(),[hit('c.txt','每人奖励50万元')])
    assert scores['hit_at_3']==0


def test_partial_multi_evidence_is_not_complete():
    scores=evaluation.grade(case(),[hit('a.txt','每人奖励50万元')])
    assert scores['hit_at_3']==1
    assert scores['evidence_coverage_at_3']==0.5
    assert scores['all_evidence_at_3']==0


def test_mrr_and_top_three_limit():
    scores=evaluation.grade(case(),[hit('c.txt','无关'),hit('a.txt','每人奖励50万元'),hit('b.txt','有效期至2027年')])
    assert scores['mrr_at_3']==0.5 and scores['all_evidence_at_3']==1
    scores=evaluation.grade(case(),[hit('c.txt','无关')]*3+[hit('a.txt','每人奖励50万元')])
    assert scores['hit_at_3']==0


def test_whitespace_only_normalization_preserves_numbers():
    assert evaluation.groups_for(case(),hit('a.txt','每人 奖励５０万元')['payload'])=={0}
    assert evaluation.groups_for(case(),hit('a.txt','每人奖励500万元')['payload'])==set()


def test_rechunking_does_not_require_fixed_chunk_id():
    p=hit('a.txt','每人奖励50万元')['payload'];p['chunk_id']='new_999'
    assert evaluation.groups_for(case(),p)=={0}


def test_equivalent_sources_can_be_labeled():
    c=case();c['evidence'][0]['alternatives'].append({'source_file':'duplicate.txt','quote':'每人奖励50万元'})
    assert evaluation.groups_for(c,hit('duplicate.txt','每人奖励50万元')['payload'])=={0}


def test_api_errors_stay_in_denominator_and_negatives_are_separate():
    rows=[{'intent_id':'A','answerable':True,'grade':{m:1 for m in evaluation.METRICS}},
          {'intent_id':'B','answerable':True,'error':{'type':'TimeoutError'}},
          {'intent_id':'C','answerable':False,'grade':{'returned_any':True}}]
    scores=evaluation.aggregate(rows)
    assert scores['positive_n']==2 and scores['hit_at_3']==0.5
    assert scores['errors']==1 and scores['negative_nonempty_rate']==1


def test_missing_index_evidence_is_reported_not_silently_dropped():
    assert not evaluation.gold_audit([case()],[])['T']['all_evidence_representable']


def test_loader_rejects_legacy_dataset(tmp_path):
    p=tmp_path/'old.json';p.write_text('[]',encoding='utf-8')
    with pytest.raises(ValueError,match='v2'):evaluation.load_dataset(p,tmp_path)


@pytest.mark.parametrize("mode", ["dense", "hybrid", "dense_default"])
def test_recording_qdrant_logs_real_filters_without_changing_query(mode):
    policy_filter = models.Filter(must=[models.FieldCondition(key="status", match=models.MatchValue(value="现行"))])
    captured = {}
    point = SimpleNamespace(id="chunk")
    def query_points(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(points=[point])
    recorder = evaluation.RecordingQdrant(SimpleNamespace(query_points=query_points))
    kwargs = dict(collection_name="policies", query_filter=policy_filter, limit=3)
    if mode == "hybrid":
        kwargs.update(query=models.FusionQuery(fusion=models.Fusion.RRF),
                      prefetch=[models.Prefetch(query=[0.1, 0.2], using="dense", limit=9)])
    else:
        kwargs.update(query=[0.1, 0.2], using="dense", score_threshold=0.5 if mode=="dense_default" else -1)
    response = recorder.query_points(**kwargs)
    # 覆盖报错发生的逐题日志写入路径，而不只是单独测试一个模型转字典的方法。
    row = json.loads(json.dumps({"query_parameters": recorder.request, "hits": []}, ensure_ascii=False))
    assert row["query_parameters"]["query_filter"]["must"][0]["match"]["value"] == "现行"
    assert captured["query_filter"] is policy_filter
    assert captured["query"] is kwargs["query"]
    assert response.points == recorder.points == [point]
    assert "query" not in row["query_parameters"] and "prefetch" not in row["query_parameters"]
    assert row["query_parameters"]["prefetch_limits"] == ([9] if mode=="hybrid" else [])


def test_existing_embedding_cache_is_reused_without_modification(tmp_path):
    path = tmp_path/"query_vectors.json"
    content = {"signature":"same-model", "vectors":{"就业问题":[0.1,0.2]}}
    path.write_text(json.dumps(content,ensure_ascii=False),encoding="utf-8")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    assert evaluation.load_cached_vectors(path,[{"id":"T","query":"就业问题"}],"same-model",2) == content["vectors"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("cache,signature", [
    ({"signature":"other-model","vectors":{"问":[0.1,0.2]}},"same-model"),
    ({"signature":"same-model","vectors":{}},"same-model"),
    ({"signature":"same-model","vectors":{"问":[0.1]}},"same-model"),
])
def test_explicit_cache_rejects_mismatch_or_missing_vectors(tmp_path,cache,signature):
    path=tmp_path/"cache.json";path.write_text(json.dumps(cache),encoding="utf-8")
    with pytest.raises(ValueError,match="未请求新的Embedding"):
        evaluation.load_cached_vectors(path,[{"id":"T","query":"问"}],signature,2)


def test_default_hybrid_uses_shared_report_settings(monkeypatch):
    from gba_policy.services import rag
    captured = {}
    monkeypatch.setattr(rag, "EMBEDDING_API_KEY", "unit-test")
    monkeypatch.setattr(rag, "embed_client", SimpleNamespace(embeddings=SimpleNamespace(
        create=lambda **kwargs: SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2])]))))
    sparse = SimpleNamespace(indices=SimpleNamespace(tolist=lambda: [1]), values=SimpleNamespace(tolist=lambda: [1.0]))
    monkeypatch.setattr(rag.sparse_model, "embed", lambda texts: [sparse])
    def query_points(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(points=[])
    monkeypatch.setattr(rag, "qdrant", SimpleNamespace(query_points=query_points))
    assert rag.retrieve_policy("求职政策")["sources"] == []
    assert rag.DEFAULT_RETRIEVAL_MODE == "hybrid"
    assert captured["query"].fusion == rag.HYBRID_FUSION == models.Fusion.DBSF
    assert [p.limit for p in captured["prefetch"]] == [rag.CANDIDATE_POOL] * 2
    assert captured["limit"] == 3 and "score_threshold" not in captured


def test_report_describes_recorded_fusion_and_candidate_pool():
    manifest = {"started_at": "test", "collection": "policies", "point_count": 1, "document_count": 1,
        "hybrid_fusion": "dbsf", "hybrid_prefetch_per_route": 20, "default_retrieval_mode": "hybrid",
        "top_k": 3, "profiles": {"dense_default": {"threshold": 0.5}}}
    report = evaluation.markdown_report(manifest, {}, [], {})
    assert "DBSF融合" in report and "hybrid预取每路20条" in report
    assert "应用默认模式为hybrid" in report and "不代表应用默认模式" in report
    assert "RRF流程" not in report and "每路9条" not in report


def test_dense_skips_sparse_embedding(monkeypatch):
    from gba_policy.services import rag
    def unexpected_sparse(*args, **kwargs):
        raise AssertionError("dense检索不应生成BM25查询向量")
    monkeypatch.setattr(rag, "EMBEDDING_API_KEY", "unit-test")
    monkeypatch.setattr(rag, "embed_client", SimpleNamespace(embeddings=SimpleNamespace(
        create=lambda **kwargs: SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2])]))))
    monkeypatch.setattr(rag, "qdrant", SimpleNamespace(query_points=lambda **kwargs: SimpleNamespace(points=[])))
    monkeypatch.setattr(rag.sparse_model, "embed", unexpected_sparse)
    assert rag.retrieve_policy("求职政策", mode="dense")["sources"] == []


@pytest.mark.parametrize("mode", ["dense", "hybrid"])
def test_traditional_query_is_normalized_before_both_retrieval_routes(monkeypatch, mode):
    from gba_policy.services import rag

    original = "香港衞生行業僱員就業計劃，每人HK$3,000"
    expected = "香港卫生行业雇员就业计划，每人HK$3,000"
    captured = {}

    def embedding(**kwargs):
        captured["dense_text"] = kwargs["input"]
        return SimpleNamespace(data=[SimpleNamespace(embedding=[0.1, 0.2])])

    def sparse_embedding(texts):
        captured["sparse_texts"] = texts
        return [SimpleNamespace(indices=SimpleNamespace(tolist=lambda: [1]),
                                values=SimpleNamespace(tolist=lambda: [1.0]))]

    monkeypatch.setattr(rag, "EMBEDDING_API_KEY", "unit-test")
    monkeypatch.setattr(rag, "embed_client", SimpleNamespace(embeddings=SimpleNamespace(create=embedding)))
    monkeypatch.setattr(rag.sparse_model, "embed", sparse_embedding)
    monkeypatch.setattr(rag, "qdrant", SimpleNamespace(query_points=lambda **kwargs: SimpleNamespace(points=[])))

    rag.retrieve_policy(original, mode=mode)
    assert captured["dense_text"] == expected
    if mode == "hybrid":
        assert captured["sparse_texts"] == [rag._tokenize_for_bm25(expected)]
    else:
        assert "sparse_texts" not in captured
    assert original == "香港衞生行業僱員就業計劃，每人HK$3,000"


def test_baseline_answer_keeps_the_original_traditional_question(monkeypatch):
    from gba_policy.services import rag

    query = "香港衞生行業有甚麼就業計劃？"
    captured = {}

    def answer(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="答复"))])

    monkeypatch.setattr(rag, "retrieve_policy", lambda *args: {"context": "政策正文", "sources": ["source"]})
    monkeypatch.setattr(rag, "llm_client", SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=answer))))
    rag.ask_policy_question(query)
    assert query in captured["messages"][1]["content"]


def test_cached_vectors_are_selected_by_the_actual_normalized_input(tmp_path):
    path = tmp_path / "vectors.json"
    path.write_text(json.dumps({"signature": "model", "vectors": {"香港卫生行业": [0.1, 0.2]}}, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    assert evaluation.load_cached_vectors(path, [{"id": "T", "query": "香港衞生行業"}], "model", 2) == {"香港卫生行业": [0.1, 0.2]}
    assert path.read_bytes() == before


def test_old_raw_query_vector_is_not_used_for_a_different_normalized_input(tmp_path):
    path = tmp_path / "vectors.json"
    path.write_text(json.dumps({"signature": "model", "vectors": {"香港衞生行業": [0.1, 0.2]}}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="未请求新的Embedding"):
        evaluation.load_cached_vectors(path, [{"id": "T", "query": "香港衞生行業"}], "model", 2)


def test_vector_preparation_normalizes_and_deduplicates_without_real_api(tmp_path):
    captured = []

    def embedding(**kwargs):
        captured.append(kwargs["input"])
        return SimpleNamespace(data=[SimpleNamespace(index=i, embedding=[0.1, 0.2])
                                     for i, _ in enumerate(kwargs["input"])])

    client = SimpleNamespace(with_options=lambda **kwargs: SimpleNamespace(embeddings=SimpleNamespace(create=embedding)))
    rag = SimpleNamespace(embed_client=client, EMBEDDING_MODEL="fake")
    cases = [{"query": "香港衞生行業"}, {"query": "香港卫生行业"}]
    vectors, errors = evaluation.prepare_vectors(rag, cases, tmp_path / "vectors.json", "model")
    assert captured == [["香港卫生行业"]]
    assert vectors == {"香港卫生行业": [0.1, 0.2]} and errors == {}
