"""入库文本归一化的回归测试。

覆盖两个已确认的语料问题：
1. 每份资料第 3 行的"来源：https://..."溯源行会污染向量与 BM25 词表（013 甚至写作繁体"來源"）。
2. 020（澳门）原文为繁体，用户提问为简体，jieba 分词后稀疏检索对不上。
"""
from pathlib import Path

import pytest

from gba_policy.text_normalize import (
    strip_provenance,
    to_simplified,
    normalize_for_index,
    normalize_for_query,
)

BACK_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BACK_DIR / "data" / "raw"


def test_strip_provenance_removes_only_url_lines():
    text = (
        "标题\n\n"
        "来源：https://a.example/x\n\n"
        "第一还款来源包括存量资金。\n"
        "來源：https://b.example/y\n"
    )
    out = strip_provenance(text)
    assert "a.example" not in out
    assert "b.example" not in out
    # 正文里含"来源"二字的句子必须保留
    assert "第一还款来源包括存量资金。" in out


def test_traditional_to_simplified_keywords():
    assert to_simplified("澳門僱主津貼證明遞交") == "澳门雇主津贴证明递交"
    assert to_simplified("否則") == "否则"
    assert to_simplified("高等教育學歷") == "高等教育学历"


def test_simplified_text_is_untouched():
    sample = "本办法自2025年2月1日起施行，有效期三年。补贴标准为每人每月3600元。"
    assert to_simplified(sample) == sample
    assert normalize_for_index(sample) == sample


def test_normalize_is_idempotent():
    text = "标题\n来源：https://x.example/a\n\n澳門津貼發放。\n"
    once = normalize_for_index(text)
    assert normalize_for_index(once) == once


def test_020_full_text_becomes_simplified():
    """020 整篇繁体（同类还有 078/079/080），转换后不应再出现繁体关键词。"""
    raw = (RAW_DIR / "020.txt").read_text(encoding="utf-8")
    conv = normalize_for_index(raw)
    for trad in ("澳門", "津貼", "僱主", "證明", "遞交"):
        assert trad not in conv
    for simp in ("澳门", "津贴", "雇主", "证明", "递交"):
        assert simp in conv


def test_simplified_text_is_untouched_after_opencc():
    """换 OpenCC 后不能顺手改坏简体文本：语料里混排的「回覆/重覆」应被修正。"""
    assert to_simplified("可留言待职员回覆电话") == "可留言待职员回复电话"
    assert to_simplified("机构重覆递交的申请") == "机构重复递交的申请"


def test_opencc_covers_chars_missing_from_legacy_table():
    """2026-11-21：手写表漏掉的高频繁体字，换成 OpenCC 后必须全部覆盖。

    080《展翅青年就業計劃》原文里 劃/報/備/構/與/複 都出现过，旧表一个都没收，
    转换后 payload 正文里仍留「计劃」「報名」，既影响 BM25 也让模型读到混排字形。
    """
    pairs = {
        "展翅青年就業計劃報名資格": "展翅青年就业计划报名资格",
        "凡具備下列条件之本澳失业人士": "凡具备下列条件之本澳失业人士",
        "機構預先通過": "机构预先通过",
        "重複報名": "重复报名",
        "勞動市場難覓得工作": "劳动市场难觅得工作",
    }
    for trad, simp in pairs.items():
        assert to_simplified(trad) == simp


def test_080_normalized_text_has_no_residual_traditional():
    """080 归一化后不应再残留 劃/報/備/構/與/複 这类繁体字。"""
    raw = (RAW_DIR / "080.txt").read_text(encoding="utf-8")
    conv = normalize_for_index(raw)
    for ch in "劃報備構與複":
        assert ch not in conv, f"080 归一化后仍含繁体字「{ch}」"
    assert "报名" in conv
    assert "计划" in conv


@pytest.mark.parametrize("path", sorted(RAW_DIR.glob("*.txt")), ids=lambda p: p.name)
def test_corpus_has_no_provenance_line_after_normalize(path):
    """归一化后，任何资料都不应再有独占一行的来源 URL。"""
    conv = normalize_for_index(path.read_text(encoding="utf-8"))
    for line in conv.splitlines():
        stripped = line.strip()
        assert not (
            stripped.startswith("来源")
            and "http" in stripped
        ), f"{path.name} 仍含溯源行：{stripped[:60]}"


@pytest.mark.parametrize("text", [
    "來源：https://example.org/a 政策正文不能删。\n",
    "来源：\nhttps://example.org/a\n申请期限不能删。",
    "资金来源：https://example.org/a\n",
])
def test_provenance_cleaner_keeps_non_standalone_source_lines(text):
    assert strip_provenance(text) == text


@pytest.mark.parametrize("line", [
    "來源：https://example.org/a\n",
    " 来源 : https://example.org/a \r\n",
    "来源：https://example.org/a",
])
def test_provenance_cleaner_removes_complete_url_line_only(line):
    assert strip_provenance("标题\n" + line) == "标题\n"


def test_hong_kong_variants_use_the_same_query_and_index_conversion():
    query = "衞生行業僱員參加就業計劃，每人HK$3,000.50，有效期2027-01-31。"
    expected = "卫生行业雇员参加就业计划，每人HK$3,000.50，有效期2027-01-31。"
    assert normalize_for_query(query) == normalize_for_index(query) == expected
    assert normalize_for_query(expected) == expected
    assert normalize_for_query("") == ""


def test_query_does_not_apply_document_provenance_cleanup():
    query = "來源：https://example.org/a\n澳門僱主津貼"
    assert normalize_for_query(query) == "来源：https://example.org/a\n澳门雇主津贴"
    assert query == "來源：https://example.org/a\n澳門僱主津貼"
