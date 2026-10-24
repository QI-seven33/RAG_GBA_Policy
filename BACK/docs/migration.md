# 迁移说明

## 保留的主链路

`api/chat.py → chat/service.py → chat/graph.py → create_agent → tools → evaluate_node → PostgreSQL checkpoint`。

保留原来流式消息和工具事件、停止任务与部分回复保存、消息物理 ID、版本组 ID、编辑重发、重新生成、原版 0 登记、active leaf 切换、历史分页、标题搜索、重命名、置顶、会话删除、上下文摘要和消息归档。2026-10-23 已将业务表名统一为 `workspaces`、`threads`、`message_versions`、`message_archive`，初始化 SQL、外键和索引声明、业务查询、归档与测试同步采用新名称。历史名称及迁移前代码保存在学习档案中。

## 文件对应

| 原文件 | 新文件 |
| --- | --- |
| `Back_end/api.py` | `src/gba_policy/api/chat.py`、`schemas/chat.py`、`main.py` |
| `Back_end/src/umi/service.py` | `src/gba_policy/chat/service.py` |
| `graph.py / llm.py / state.py` | `src/gba_policy/chat/` 同名文件 |
| `compact_middleware.py / archive.py / message_utils.py` | `src/gba_policy/chat/` 同名文件 |
| `store.py`（SQLite） | 参考旧 RAG 的 `pg_store.py` 适配为 `src/gba_policy/db/pg_store.py` |
| 旧 RAG 的 `src/services/rag.py` | `src/gba_policy/services/rag.py` |
| 旧 RAG 的 `src/scripts/ingest.py` | `src/gba_policy/scripts/ingest.py` |
| 两个项目的 `config.py` | `src/gba_policy/config.py` |

## 必要改动

1. 数据库采用 Psycopg 官方异步池；SQL 参数从 `?` 改为 `%s`，时间函数改为 `CURRENT_TIMESTAMP`，唯一冲突捕获改为 `UniqueViolation`，结果行使用 `dict_row`，置顶字段使用 PG BOOLEAN。涉及 SQLite 的原始解释不放在 PostgreSQL 代码旁误导学习，原文全部归档。
2. 去掉 `mode=work` 分流、Runner、LocalDir/沙箱、worktree 字段、work 请求门禁和工作区创建/删除路由；保留 `default_chat` 的只读工作区查询以兼容原聊天模型。运行依赖不包含 `openai-agents`、`deepagents`、SQLite。
3. 保留原 middleware 与外层 StateGraph；新增 `search_policy` 工具连接 Qdrant。agent 只检索原文后生成一次答案，独立的 `ask_policy_question` 入口也保留。联网搜索代码和注释保留为可选工具，默认关闭，政策问答优先本地证据。
4. 默认提示词从 Umi 人设改为人才政策问答约束，原人设完整保存。接口仍保留原 `/api/chat/...` 路径和 SSE 帧形式。请求不再接受 work 模式。
5. 修正跨进程不稳定的 `hash()` 片段 ID，用标准 `uuid5` 保证同一文件片段重复入库覆盖原记录；文件更新缩短后清理多余旧片段。修复超长段落只切一次的问题。保留原自然段拼接方法。
6. PG 返回的 datetime 转成原来前端期望的毫秒时间戳；流式 content 通过已有 `content_to_text` 兼容 LangChain 列表内容。摘要流事件标注为内部事件，避免混入答案。
7. 保留分支分配逻辑，修正并发重试成功后回复版本号仍沿用预先计算值的问题。
8. 环境变量固定从 BACK/.env 读取，不受 PyCharm 工作目录影响；原 `.venv` 与 SDK 名称保留，Windows 启动入口显式使用 SelectorEventLoop。

没有添加仓储抽象、ORM、手写向量数据库适配层或自建事件框架。今后业务模型增多时再选择 SQLModel/SQLAlchemy 和 Alembic；当前初始化适用于新库，`CREATE TABLE IF NOT EXISTS` 不承担未来数据库结构迁移。

## 当前数据范围

只复制两份原始 txt 文档并重新入库，没有搬运旧 Qdrant 的二进制存储。文件中现有日期和表述保持原样；旧政策文件的存在不能证明截至今天仍然有效。当前来源粒度是文件名和片段号；后续建议在入库 payload 中补充官方 URL、发文机关、文号、生效与失效日期。

本次工作完成的是后端迁移和可运行 RAG 基础链路；未建立整个大湾区完整政策库，也未接入前端或用户认证。
