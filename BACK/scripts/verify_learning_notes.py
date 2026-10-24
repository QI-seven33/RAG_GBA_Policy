"""校验原始学习档案是否逐字完整；不会修改任何文件。"""
from pathlib import Path
import hashlib
import json


def main():
    root = Path(__file__).resolve().parents[1]
    entries = json.loads((root / "docs/learning/manifest.json").read_text(encoding="utf-8"))
    for entry in entries:
        snapshot = root / entry["snapshot"]
        actual = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        if actual != entry["sha256"]:
            raise RuntimeError(f"原始档案发生变化：{snapshot}")
    print(f"校验通过：{len(entries)} 个原始文件，{sum(item['comments'] for item in entries)} 条 Python 注释，SHA-256 全部一致。")


if __name__ == "__main__":
    main()
