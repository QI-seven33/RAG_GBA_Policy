from gba_policy.services.rag import retrieve_policy


def test_guangzhou_query():
    """测试广州查询，验证过滤功能"""
    result = retrieve_policy("广州人才入户需要什么条件？")

    print("\n--- 测试广州 ---")
    assert len(result["sources"]) > 0, "广州查询未命中任何数据"

    for src in result["sources"]:
        print(f"命中: {src.city} | {src.title} | URL: {src.source_url}")
        # 断言：只要查询了广州，返回的城市不能包含深圳
        assert src.city == "广州", f"过滤失败，混入了 {src.city} 的数据"


def test_shenzhen_query():
    """测试深圳查询，验证过滤功能"""
    result = retrieve_policy("深圳鹏城工匠评选办法的有效期是多久？")

    print("\n--- 测试深圳 ---")
    assert len(result["sources"]) > 0, "深圳查询未命中任何数据"

    for src in result["sources"]:
        print(f"命中: {src.city} | {src.title} | URL: {src.source_url}")
        assert src.city == "深圳", f"过滤失败，混入了 {src.city} 的数据"