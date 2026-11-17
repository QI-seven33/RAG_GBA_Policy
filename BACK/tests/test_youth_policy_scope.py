"""核对业务约束与入库前基本检查，不连接模型或数据库。"""
from types import SimpleNamespace
import json
import pytest
from gba_policy.policy_scope import POLICY_RULES, current_turn_messages
from gba_policy.corpus import validate_corpus_files

def test_fallback_uses_only_latest_turn():
    old = SimpleNamespace(type="tool", content="旧轮奖励")
    current = SimpleNamespace(type="tool", content="本轮就业见习")
    messages = [SimpleNamespace(type="human"), old, SimpleNamespace(type="human"), current]
    assert current_turn_messages(messages) == [current]

def corpus_files(tmp_path):
    raw = tmp_path / "data/raw"
    raw.mkdir(parents=True)
    policy = raw / "001.txt"
    policy.write_text("官方政策原文", encoding="utf-8")
    metadata = {"001.txt": {"document_id":"policy_001", "title":"政策原文", "source_url":"https://example.gov.cn/policy", "city":"广东", "status":"现行"}}
    mapping = tmp_path/"data/metadata.json"
    mapping.write_text(json.dumps(metadata),encoding="utf-8")
    return policy, mapping, metadata

def test_corpus_allows_user_edits_without_version_manifest(tmp_path):
    policy, mapping, metadata = corpus_files(tmp_path)
    assert validate_corpus_files(tmp_path) == metadata
    policy.write_text("用户修改后的政策原文",encoding="utf-8")
    metadata["001.txt"]["title"]="用户复核的新标题"
    mapping.write_text(json.dumps(metadata),encoding="utf-8")
    assert validate_corpus_files(tmp_path) == metadata

def test_corpus_rejects_metadata_file_mismatch(tmp_path):
    _, mapping, _ = corpus_files(tmp_path)
    mapping.write_text("{}",encoding="utf-8")
    with pytest.raises(ValueError, match="尚未删除旧集合"):
        validate_corpus_files(tmp_path)

def test_corpus_rejects_empty_document(tmp_path):
    policy, _, _ = corpus_files(tmp_path)
    policy.write_text(" \n",encoding="utf-8")
    with pytest.raises(ValueError,match="正文为空"):
        validate_corpus_files(tmp_path)

def test_corpus_rejects_duplicate_document_ids(tmp_path):
    policy, mapping, metadata = corpus_files(tmp_path)
    policy.with_name("002.txt").write_text("另一份政策",encoding="utf-8")
    metadata["002.txt"]=dict(metadata["001.txt"])
    mapping.write_text(json.dumps(metadata),encoding="utf-8")
    with pytest.raises(ValueError,match="document_id重复"):
        validate_corpus_files(tmp_path)

def test_corpus_rejects_missing_required_metadata(tmp_path):
    _, mapping, metadata = corpus_files(tmp_path)
    metadata["001.txt"].pop("source_url")
    mapping.write_text(json.dumps(metadata),encoding="utf-8")
    with pytest.raises(ValueError,match="缺少必要元数据"):
        validate_corpus_files(tmp_path)
def test_policy_rules_preserve_eligibility_and_actual_applicant():
    assert "不自行规定统一的青年年龄" in POLICY_RULES
    assert "谁申请、谁领取" in POLICY_RULES
    assert "区县政策不能当作全市政策" in POLICY_RULES

def test_scope_accepts_current_turn_without_tool_results():
    assert current_turn_messages([SimpleNamespace(type="human")]) == []
