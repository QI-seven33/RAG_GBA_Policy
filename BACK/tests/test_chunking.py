"""结构化切分 chunk_policy_text 的关键性质回归测试。

每条断言都对应一个已经实际踩到的坑，不是为覆盖率凑数：

1. soft_limit 必须真的传入递归层。2026-11-18 实测：_emit 的递归调用和
   chunk_policy_text 的顶层调用都没带 soft_limit，导致 soft_limit 取
   300/600/800/1200 时 005.txt 的输出完全相同（13 块、块长一致），
   做消融实验会得到"软阈值对召回无影响"的错误结论。
2. 不能出现纯标题块。旧版 chunk_text 有 19 个"五、其他事项"这种只有标题
   的块，单独占一个向量但零信息量。
3. 章节前缀必须跟随真实章节。旧版给 003/005/009/015 的全部 100 块都打
   "第一章"，问"第四章"的内容时前缀还是"第一章"，严重伤语义。
4. 短文档必须整篇成块。014 的四类资格被拆成 4 块后，评测 P014 的
   all_evidence@3 在结构上不可能为 1。
5. FAQ 必须问答成组。019 香港问答被按长度硬切后，问题在块尾、答案在
   下一块开头，39 个问号没有一处对齐块边界。
6. 任何块都不得超过 chunk_size 硬上限。
7. _split_text 的 overlap 必须小于 budget。11-18 构造样例实测：
   1200 字单段落 + 208 字路径 + chunk_size=205/overlap=204 时，
   无守卫输出 2 块共 204 字（丢 83% 内容），有守卫输出 6 块共 1200 字。

构造样例的两个注意点（都是实测踩出来的，改样例时别踩回去）：
- _HEAD_PATTERNS 只认中文数字编号（第[一二三四五六七八九十百]+章），不认"第1章"。
- 整篇不足 chunk_size 时，规则 0 会直接整篇成块，根本走不到 FAQ / 递归打包
  分支。所以凡是测分支行为的样例，都必须撑到 1200 字以上。
- 一级标题（第X章）下的块 path 为空（_emit 的 path 只放祖先、不含自身标题），
  所以"章前缀"必须靠下钻到条/节才看得到；只测章级整块输出会得到空前缀。

已知成本：import gba_policy.scripts.ingest 会加载 fastembed 的 BM25 模型
（约 4 秒），因为 Qdrant 客户端、Embedding 客户端、稀疏模型都在模块级构造。
切分函数是纯函数，本身不需要这些依赖；若日后把切分逻辑抽到
gba_policy/chunking.py，这个 import 成本可以去掉。
"""
import re

import pytest

from gba_policy.scripts.ingest import (
    _Block,
    _merge_short,
    _split_text,
    chunk_policy_text,
)

CN_NUM = "一二三四五六七八九十"

_PATH_PREFIX = re.compile(r"^【([^】]+)】\n?")


def _make_nested(n_chapters: int = 4, n_sections: int = 5, n_items: int = 8) -> str:
    """构造"第X章 > 一、 > （一）"三级结构的文档。

    刻意让每节（约 1200 字）大于 soft_limit=800、每项（约 146 字）大于
    min_chars=120，这样 soft_limit 收紧时才会真正多下钻一层、且短块合并
    不会介入，块数变化只反映 soft_limit 的效果。
    """
    assert n_chapters <= len(CN_NUM) and n_sections <= len(CN_NUM)
    lines = ["某某市就业创业补贴实施办法"]
    for ci in range(n_chapters):
        lines.append(f"第{CN_NUM[ci]}章 第{ci + 1}部分内容")
        for si in range(n_sections):
            lines.append(f"{CN_NUM[si]}、第{si + 1}节的具体规定")
            for pi in range(n_items):
                lines.append(f"（{CN_NUM[pi]}）第{pi + 1}项" + "具体规定内容。" * 20)
    return "\n".join(lines) + "\n"


def _make_long_faq(n_pairs: int = 4) -> str:
    """构造 FAQ 文档；正文必须超过 chunk_size，否则规则 0 会整篇成块、走不到 FAQ 分支。"""
    lines = ["大湾区青年就业计划常见问题"]
    for i in range(n_pairs):
        lines.append(f"第{i + 1}个问题是什么？")
        lines.append("这是一段刻意写长的答案，用来把整篇文档撑到一千二百字以上，确保规则零不会提前整篇返回。" * 10)
    return "\n".join(lines) + "\n"


def _strip_path(chunk: str) -> str:
    """去掉块首的【结构路径】，只看正文部分。"""
    return _PATH_PREFIX.sub("", chunk, count=1).strip()


def _prefixes(chunks) -> list[str]:
    return [m.group(1) for c in chunks if (m := _PATH_PREFIX.match(c))]


# ------------------------------------------------------------------ 参数传递


def test_soft_limit_actually_reaches_recursive_calls():
    """soft_limit 变小必须让块数变多。

    这是 11-18 修的 bug 的回归测试：递归调用漏传 soft_limit 时，无论外部传
    400 还是 1200，递归层永远吃默认 800，块数完全相同，本断言会失败。
    """
    doc = _make_nested()
    loose = chunk_policy_text(doc, chunk_size=1200, soft_limit=1200)
    tight = chunk_policy_text(doc, chunk_size=1200, soft_limit=500)

    assert len(tight) > len(loose), (
        f"soft_limit 从 1200 降到 500 后块数没有增加（loose={len(loose)}, tight={len(tight)}），"
        "说明 soft_limit 没有传入 _emit 的递归层"
    )


def test_soft_limit_monotonic_over_three_levels():
    """三档粒度必须单调不降，且最松与最紧两档要有区别。"""
    doc = _make_nested()
    counts = [
        len(chunk_policy_text(doc, chunk_size=1200, soft_limit=s))
        for s in (1200, 800, 500)
    ]
    assert counts[0] <= counts[1] <= counts[2], f"块数未随 soft_limit 收紧而单调增加: {counts}"
    assert counts[0] < counts[2], f"最松与最紧两档块数相同，参数等于没生效: {counts}"


def test_invalid_soft_limit_raises():
    """soft_limit 大于 chunk_size 或非正数时应当直接报错，而不是静默算出怪结果。"""
    doc = _make_nested(1, 1, 1)
    with pytest.raises(ValueError):
        chunk_policy_text(doc, chunk_size=1200, soft_limit=1201)
    with pytest.raises(ValueError):
        chunk_policy_text(doc, chunk_size=1200, soft_limit=0)
    with pytest.raises(ValueError):
        chunk_policy_text(doc, chunk_size=1200, overlap=1200)


# ------------------------------------------------------------------ 块结构


def test_no_bare_heading_chunks():
    """不允许出现只有标题、没有正文的块（旧版有 19 个）。"""
    doc = _make_nested(n_chapters=3, n_sections=3, n_items=3)
    for chunk in chunk_policy_text(doc):
        assert _strip_path(chunk), f"出现纯标题块: {chunk!r}"


def test_never_exceeds_chunk_size():
    """任何块的完整长度（含【路径】前缀）都不得超过 chunk_size。"""
    doc = _make_nested()
    for chunk_size in (600, 800, 1200):
        for chunk in chunk_policy_text(doc, chunk_size=chunk_size, soft_limit=min(chunk_size, 500)):
            assert len(chunk) <= chunk_size, f"块长 {len(chunk)} 超过上限 {chunk_size}: {chunk[:60]!r}"


def test_chapter_prefix_follows_real_chapter():
    """章前缀必须跟随真实章节，不能全篇都打"第一章"。"""
    doc = _make_nested(n_chapters=4, n_sections=4, n_items=6)
    prefixes = _prefixes(chunk_policy_text(doc, chunk_size=1200, soft_limit=800))

    chapters = {p.split(" > ")[0] for p in prefixes}
    assert len(chapters) > 1, f"所有块的前缀都来自同一章: {chapters}"
    # 旧版 bug 的具体形态：全篇 100 块的前缀都是"第一章"
    assert "第一章" not in chapters or len(chapters) > 1


def test_short_document_stays_in_one_chunk():
    """014 场景：整篇不足 chunk_size 时不做任何拆分，四类资格必须同块。"""
    doc = (
        "深圳市一次性求职补贴申请条件\n"
        "（一）毕业2年内的高校毕业生。\n"
        "（二）在深圳市登记失业并办理求职登记。\n"
        "（三）与用人单位签订1年以上劳动合同。\n"
        "（四）非机关事业单位在编人员。\n"
    )
    chunks = chunk_policy_text(doc)
    assert len(chunks) == 1, f"短文档被拆成了 {len(chunks)} 块"
    assert "（四）" in chunks[0]


# ------------------------------------------------------------------ FAQ


def test_faq_keeps_question_with_its_answer():
    """每个 FAQ 块都必须自带问题行，不能让答案和问题分家。"""
    doc = _make_long_faq(n_pairs=4)
    chunks = chunk_policy_text(doc)

    # 确认真的走了 FAQ 分支（没被规则 0 整篇吞掉）
    assert len(chunks) > 1, "长 FAQ 未进入 FAQ 分支，仍是整篇成块"
    for chunk in chunks:
        assert "？" in chunk, f"FAQ 块缺少问题行: {chunk[:60]!r}"


def test_faq_question_is_prefix_of_its_block():
    """问题应当出现在块的靠前位置，而不是被答案挤到块尾。"""
    doc = _make_long_faq(n_pairs=4)
    for chunk in chunk_policy_text(doc):
        q_pos = chunk.find("？")
        assert q_pos != -1, f"块内无问号: {chunk[:60]!r}"
        # 问题行含问号，问号不应出现在块的最后 20% 里
        assert q_pos < len(chunk) * 0.8, f"问号出现在块尾，问答可能被拆开: {chunk[:80]!r}"


# ------------------------------------------------------------------ 硬切兜底


def test_split_text_guard_preserves_all_content():
    """_split_text 在 overlap >= budget 时必须保住全部内容。

    11-18 构造样例实测：无守卫时 para[budget - overlap:] 切到负索引，
    1200 字只剩 204 字（丢 83%）。
    """
    para = "".join(f"第{i:03d}段内容用于测试超长段落硬切行为。" for i in range(60))
    path = "长" * 120
    blocks = _split_text(para, path, parent="短" * 80, chunk_size=205, overlap=204)

    assert sum(len(b.text) for b in blocks) >= len(para), "硬切后总字数少于原文，说明丢了内容"
    assert para[-20:] in "".join(b.text for b in blocks), "原文尾部丢失"


def test_split_text_normal_params_unchanged():
    """正常参数下守卫不应生效：总字数应略多于原文（有重叠），但不能异常膨胀。"""
    para = "".join(f"第{i:03d}段内容用于测试超长段落硬切行为。" for i in range(60))
    blocks = _split_text(para, "第一章 总则", parent="", chunk_size=1200, overlap=100)
    total = sum(len(b.text) for b in blocks)
    assert total >= len(para), "正常参数下不应丢字"
    assert total < len(para) * 1.2, "重叠比例异常，守卫可能误伤正常参数"


# ------------------------------------------------------------------ 短块合并


def test_merge_short_only_merges_same_path():
    """短块只能与路径完全相同的相邻块合并，不能把第二章的内容挂到第一章下。"""
    blocks = [
        _Block(path="第一章", parent="", text="短句"),
        _Block(path="第二章", parent="", text="另一章的正文内容，不该与第一章合并"),
    ]
    merged = _merge_short(blocks, chunk_size=1200, min_chars=120)
    assert len(merged) == 2, "跨路径合并了，会把不同章节的内容混进同一块"


def test_merge_short_merges_adjacent_same_path():
    """同路径的相邻短块应当合并，避免碎片块。"""
    blocks = [
        _Block(path="第一章", parent="", text="短句一"),
        _Block(path="第一章", parent="", text="短句二"),
    ]
    merged = _merge_short(blocks, chunk_size=1200, min_chars=120)
    assert len(merged) == 1, "同路径相邻短块没有合并"
    assert "短句一" in merged[0].text and "短句二" in merged[0].text


def test_merge_short_respects_chunk_size():
    """合并后超过 chunk_size 时不能合并。"""
    blocks = [
        _Block(path="第一章", parent="", text="短句"),
        _Block(path="第一章", parent="", text="长" * 100),
    ]
    merged = _merge_short(blocks, chunk_size=50, min_chars=120)
    assert len(merged) == 2, "合并后超过了 chunk_size 上限"


def test_single_long_article_uses_hard_split():
    paragraph = "".join(f"正文段落{i:04d}。" for i in range(400))
    chunks = chunk_policy_text("条款边界示例\n第一条 " + paragraph)
    assert len(chunks) > 1
    assert max(map(len, chunks)) <= 1200
    assert paragraph[:100] in "".join(chunks)
    assert paragraph[-100:] in "".join(chunks)
