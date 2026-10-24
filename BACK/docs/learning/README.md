# 原始学习笔记和代码

这里完整保存迁移前的 40 个源码与配置文件，包含 780 条 Python 注释。原始字节、编码和换行保持一致，SHA-256 记录在 `manifest.json`。旧项目本身没有修改。

`originals/umi/` 是 Seven_Umi/Back_end 的聊天链路、SQLite 存储和 work 概念；`originals/rag/` 是旧 RAG 项目的全部 Python 源码和 Compose。文件采用 `.py.txt` 后缀，避免 PyCharm 把旧依赖识别为新项目运行代码，也避免误执行旧 work 代码。可以直接打开阅读。

与当前实现仍一致的学习注释保留在运行代码中。SQLite 专属说明、移除的 work 代码、旧切块和 ID 写法以及被拆分的历史代码，全部保存在原始档案；`relocated-comments.json` 逐条列出未出现在运行文件里的原始注释内容、原路径和行号。这个列表表示位置变化，不表示这些笔记错误或被丢弃。注释不因格式整理而改写原文。

运行校验：

```powershell
uv run python scripts/verify_learning_notes.py
```

阅读顺序建议：先看 `src/gba_policy/chat/service.py` 里的现有聊天链路；数据库部分对照 `originals/umi/src/umi/store.py.txt` 和 `src/gba_policy/db/pg_store.py`；work 相关笔记集中对照原 `service.py.txt` 的 Work 门禁、`work_stream` 和 `work_agent.py.txt`。
