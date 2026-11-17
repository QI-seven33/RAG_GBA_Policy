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
    """020 是唯一整篇繁体的资料，转换后不应再出现繁体关键词。"""
    raw = (RAW_DIR / "020.txt").read_text(encoding="utf-8")
    conv = normalize_for_index(raw)
    for trad in ("澳門", "津貼", "僱主", "證明", "遞交"):
        assert trad not in conv
    for simp in ("澳门", "津贴", "雇主", "证明", "递交"):
        assert simp in conv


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
