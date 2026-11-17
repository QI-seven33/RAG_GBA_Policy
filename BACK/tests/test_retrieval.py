# test_retrieval.py
import time
import os
import pytest

# 定义测试用的 Query
TEST_QUERIES = [
    # 1. 测精确文号匹配 (BM25 强项)
    "广东省就业创业补贴补助申请办理指导清单的文号是什么？",
    # 2. 测具体数字条件 (BM25 强项)
    "东莞一次性求职补贴发给学生个人还是学校？",
    # 3. 测长句/口语化语义 (Dense 强项)
    "我毕业一年，在广州灵活就业并交社保，能申请什么就业补贴？",
    # 4. 测特定政策术语
    "深圳用人单位吸纳青年参加就业见习，补贴发给谁？",
    # 5. 测补贴类信息 (容易召回相似但不对应具体城市的政策)
    "澳门青年在横琴就业可以申请哪些补贴？"
]


def run_comparison():
    from gba_policy.services.rag import retrieve_policy
    print("=" * 80)
    print("🔍 开始 RAG 检索效果对比测试 (Dense vs Hybrid)")
    print("=" * 80)

    for query in TEST_QUERIES:
        print(f"\n\n❓ 测试 Query: 【{query}】")

        # ---------------- 测试 Dense ----------------
        print(f"\n--- [纯 Dense 模式] ---")
        start_time = time.time()
        # 注意：这里如果密度的阈值卡得比较严（0.5），可能会返回空，测试时可以稍微放宽或去掉阈值
        res_dense = retrieve_policy(query, top_k=3, mode="dense", score_threshold=0.3)
        latency_dense = int((time.time() - start_time) * 1000)

        if not res_dense["sources"]:
            print("  ❌ 未召回到任何结果 (可能被 score_threshold 截断了)")
        else:
            for idx, src in enumerate(res_dense["sources"], 1):
                print(f"  [{idx}] 文档: {src.title} | 章节: {src.section_title} | 块ID: {src.chunk_id}")
        print(f"  ⏱️ 耗时: {latency_dense} ms")

        # ---------------- 测试 Hybrid ----------------
        print(f"\n--- [Hybrid 模式 (Dense + Sparse RRF)] ---")
        start_time = time.time()
        res_hybrid = retrieve_policy(query, top_k=3, mode="hybrid")
        latency_hybrid = int((time.time() - start_time) * 1000)

        if not res_hybrid["sources"]:
            print("  ❌ 未召回到任何结果")
        else:
            for idx, src in enumerate(res_hybrid["sources"], 1):
                print(f"  [{idx}] 文档: {src.title} | 章节: {src.section_title} | 块ID: {src.chunk_id}")
        print(f"  ⏱️ 耗时: {latency_hybrid} ms")

        print("-" * 80)

        # 暂停一下，防止如果调用了某些限流的 API 被封
        time.sleep(1)


@pytest.mark.skipif(os.getenv("RUN_LIVE_RETRIEVAL") != "1", reason="手动入库后设置RUN_LIVE_RETRIEVAL=1才运行真实Embedding对比；正式成绩使用eval/run_hit3.py。")
def test_retrieval():
    """为了兼容 pytest，把主逻辑包进一个 test_ 开头的函数里"""
    run_comparison()

if __name__ == "__main__":
    run_comparison()
