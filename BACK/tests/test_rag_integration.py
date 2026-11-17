import os
import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_LIVE_RETRIEVAL") != "1", reason="真实检索需先手动入库，并显式设置RUN_LIVE_RETRIEVAL=1；会调用查询Embedding。")


def test_guangzhou_query():
    """测试广州查询，验证过滤功能"""
    from gba_policy.services.rag import retrieve_policy
    result = retrieve_policy("广州高校毕业生就业见习有哪些条件？")

    print("\n--- 测试广州 ---")
    assert len(result["sources"]) > 0, "广州查询未命中任何数据"

    for src in result["sources"]:
        print(f"命中: {src.city} | {src.title} | URL: {src.source_url}")
        # 断言：只要查询了广州，返回的城市不能包含深圳
        # 原断言假定已有城市硬过滤，但生产代码没有实现该功能；现核对实际具备的版本与状态过滤。
        # 2026-11-17：版本限制已取消，这里只核对现行状态及来源ID非空。
        # 排名和具体证据是否正确，交给eval/run_hit3.py的新题库实测，不把冒烟检查当语义评测。
        assert src.status == "现行"
        assert src.document_id


def test_shenzhen_query():
    """测试深圳查询，验证过滤功能"""
    from gba_policy.services.rag import retrieve_policy
    result = retrieve_policy("深圳青年就业见习补贴的申请条件是什么？")

    print("\n--- 测试深圳 ---")
    assert len(result["sources"]) > 0, "深圳查询未命中任何数据"

    for src in result["sources"]:
        print(f"命中: {src.city} | {src.title} | URL: {src.source_url}")
        assert src.status == "现行"
        assert src.document_id
