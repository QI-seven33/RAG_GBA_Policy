from gba_policy.services.rag import retrieve_policy


def test_query(query_text):
    print(f"\n================ 正在测试查询: {query_text} ================")
    result = retrieve_policy(query_text)

    # 看看检索出的上下文文本（给模型看的）
    print("【上下文片段】:")
    print(result["context"][:300] + "...\n")  # 截取前300字打印

    # 看看结构化数据（给前端看的）
    print("【命中政策源】:")
    if not result["sources"]:
        print("❌ 未命中任何数据")

    for i, src in enumerate(result["sources"], 1):
        print(f"  [{i}] 城市: {src.city} | 政策名: {src.title}")
        print(f"      文号: {src.policy_no}")
        print(f"      链接: {src.source_url}")
        print(f"      片段: {src.section_title} (ID: {src.chunk_id})")


if __name__ == "__main__":
    # 测试 1：明确带城市名（测试过滤功能）
    test_query("广州人才入户需要什么条件？")

    # 测试 2：测试跨城市检索能力（如果不带城市名，可能会混合检索）
    test_query("鹏城工匠评选办法的有效期是多久？")