# test_retrieval.py
import time
from gba_policy.services.rag import retrieve_policy

# 定义测试用的 Query
TEST_QUERIES = [
    # 1. 测精确文号匹配 (BM25 强项)
    "广州市引进人才入户管理办法的文号是多少？",
    # 2. 测具体数字条件 (BM25 强项)
    "博士研究生学历的人才，入户年龄限制是几岁？",
    # 3. 测长句/口语化语义 (Dense 强项)
    "我是在广州刚毕业的大学生，想留下来工作并落户，需要满足哪些条件？",
    # 4. 测特定政策术语
    "深圳的鹏城工匠评选有什么要求？",
    # 5. 测补贴类信息 (容易召回相似但不对应具体城市的政策)
    "珠海市对高层次人才有什么具体的资金补贴？"
]


def run_comparison():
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


def test_retrieval():
    """为了兼容 pytest，把主逻辑包进一个 test_ 开头的函数里"""
    run_comparison()

if __name__ == "__main__":
    run_comparison()