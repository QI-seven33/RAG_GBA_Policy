"""入库前的基本文件检查；不管理版本、不锁定哈希，不执行切分或数据库操作。"""
import json
from pathlib import Path

BACK_DIR = Path(__file__).resolve().parents[2]

def validate_corpus_files(back_dir=None):
    base = Path(back_dir) if back_dir else BACK_DIR
    raw = {p.name: p for p in (base / "data/raw").glob("*.txt")}
    if not raw:
        raise ValueError("data/raw没有政策TXT文件；尚未删除旧集合。")
    metadata = json.loads((base / "data/metadata.json").read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or set(metadata) != set(raw):
        raise ValueError("metadata.json的文件名必须与data/raw中的TXT一一对应；尚未删除旧集合。")
    ids = set()
    for name, path in raw.items():
        if not path.read_text(encoding="utf-8").strip():
            raise ValueError(f"{name}正文为空；尚未删除旧集合。")
        info = metadata[name]
        required = ("document_id", "title", "source_url", "city", "status")
        if not isinstance(info, dict) or any(not isinstance(info.get(k), str) or not info[k].strip() for k in required):
            raise ValueError(f"{name}缺少必要元数据：{', '.join(required)}；尚未删除旧集合。")
        if info["document_id"] in ids:
            raise ValueError(f"{name}的document_id重复，会造成片段覆盖；尚未删除旧集合。")
        ids.add(info["document_id"])
    return metadata

# 2026-11-17：ensure_active_index已移除。以下原注释保留为学习记录，不再执行该设计。
# 每次只做计数检查，不缓存失败状态；用户完成入库后无需重启即可重试。
