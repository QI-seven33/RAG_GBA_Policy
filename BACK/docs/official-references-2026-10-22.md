# 官方资料核查（2026-10-22，Asia/Shanghai）

规范选择依据实际查询的官方资料；没有把某一种第三方模板称为唯一社区标准。

| 选择 | 官方资料 | 本项目使用方式 |
| --- | --- | --- |
| src 包结构 | [PyPA: src layout vs flat layout](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/) | `src/gba_policy`，可编辑安装，避免依赖当前目录导包 |
| 项目依赖与解释器 | [uv 项目结构](https://docs.astral.sh/uv/concepts/projects/layout/) | `pyproject.toml`、`uv.lock`、已有 `.venv` |
| FastAPI 模块拆分 | [Bigger Applications](https://fastapi.tiangolo.com/tutorial/bigger-applications/) | 应用入口、APIRouter 和请求模型分离 |
| 启停资源 | [FastAPI Lifespan](https://fastapi.tiangolo.com/advanced/events/) | 启动连接池与图，退出关闭资源 |
| 检查点持久化 | [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)、[Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory) | 官方 `AsyncPostgresSaver` 和 `setup()` |
| PG 并发与连接池 | [Psycopg Pool](https://www.psycopg.org/psycopg3/docs/advanced/pool.html)、[异步连接](https://www.psycopg.org/psycopg3/docs/advanced/async.html) | 业务查询借用连接；`dict_row`、`autocommit`；Windows Selector 事件循环 |
| Qdrant | [Qdrant releases](https://github.com/qdrant/qdrant/releases)、[LangChain 集成](https://docs.langchain.com/oss/python/integrations/vectorstores/qdrant) | 固定服务端 `v1.19.2`，保留熟悉的 `query_points` API，把检索封装为 LangChain tool |
| PostgreSQL 镜像 | [官方 Docker 镜像](https://hub.docker.com/_/postgres)、[版本政策](https://www.postgresql.org/support/versioning/) | 使用稳定版 `18.6`；未选 19 RC；按 18 版镜像要求挂载 `/var/lib/postgresql` |
| PyCharm | [Configure a uv environment](https://www.jetbrains.com/help/pycharm/uv.html) | 复用已存在的 `uv (BACK)` 解释器，增加共享运行配置 |

实际解析的核心依赖（完整版本和哈希以 `uv.lock` 为准）：

| 包 | 锁定版本 |
| --- | --- |
| fastapi | 0.157.0 |
| langchain | 1.4.7 |
| langchain-core | 1.6.13 |
| langchain-openai | 1.7.2 |
| langgraph | 1.2.16 |
| langgraph-checkpoint-postgres | 3.2.0 |
| psycopg | 3.3.6 |
| psycopg-pool | 3.3.3 |
| qdrant-client | 1.19.1 |
| openai | 3.36.1 |
| uvicorn | 0.54.0 |
| pydantic | 2.14.1 |

Python 保持本机已有的 3.13.13，不为迁移额外切换解释器。`exclude-newer` 将本次解析上限固定为 2026-10-22；以后主动升级时应同时调整这个时间并执行 `uv lock --upgrade`，复测后再提交锁文件。

RAG 代码沿用 OpenAI 兼容 Embedding SDK 和 Qdrant 官方客户端。现阶段没有额外引入 LangChain VectorStore 适配层，避免为同一条简单检索增加两套入口；未来需要混合检索时可按官方 `QdrantVectorStore` 集成扩展。
