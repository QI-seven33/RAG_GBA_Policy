# 粤港澳大湾区人才政策智能问答平台 · 后端

FastAPI + LangChain + LangGraph + PostgreSQL + Qdrant。保留原聊天链路中熟悉的函数写法和学习注释，业务表名已与当前 PostgreSQL 数据库统一。

## 在 PyCharm 中继续开发

直接打开 `E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK`。原来的解释器 `.venv\Scripts\python.exe` 已同步依赖，SDK 名 `uv (BACK)` 保留，`src` 已标记为源码目录。

运行共享配置 **GBA Policy FastAPI**，或直接右键 `main.py` 运行/调试。主入口已处理 Windows 上 Psycopg 所需的 Selector 事件循环。日常开发优先使用这个入口。

数据库容器已创建并采用 `unless-stopped` 自动重启；Docker Desktop 重启后会恢复。若你手动停止了容器，在项目根目录运行 `docker compose up -d --wait`。

```powershell
cd E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK
uv sync --locked
uv run python main.py
```

服务启动后访问：

- API 文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- 健康检查：[http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
- Qdrant 控制台：[http://127.0.0.1:6335/dashboard](http://127.0.0.1:6335/dashboard)
- PostgreSQL：`127.0.0.1:5433`，数据库 `gba_policy`，用户 `gba_admin`，密码见根目录 `.env`。

同样可运行 `uv run gba-api`。不建议在 Windows 下直接绕过入口执行裸 `asyncio.run` 或自行改变 Uvicorn 事件循环配置。

## 代码入口

```text
BACK/
  main.py                    # PyCharm 直接运行
  pyproject.toml / uv.lock    # 依赖声明与实际锁定版本
  .env / .env.example        # 本地配置 / 可提交的配置模板
  src/gba_policy/
    main.py                  # FastAPI、lifespan、跨域和启动入口
    config.py                # 路径稳定的环境配置
    api/chat.py              # 保留原接口的 APIRouter
    schemas/chat.py          # 请求模型
    chat/                    # 聊天链路及学习注释
    db/pg_store.py           # 官方 PG pool + AsyncPostgresSaver
    services/rag.py          # 原 Qdrant 检索与独立问答入口
    scripts/ingest.py        # 原文切块、Embedding、入库
  data/raw/                  # 原来的两份政策 txt
  tests/                     # 实际数据库回归检查
  docs/learning/             # 原始学习档案、哈希与注释位置清单
```

## 首次配置与文档导入

本次已迁入原项目实际使用的模型名称、服务地址和 API Key。只迁入聊天和 Embedding 必需项；旧数据库地址、OSS 等无关密钥不迁移。密钥只在本机 `.env` 中，不进入代码或说明文档。

其他机器部署时，从根目录和 BACK 的 `.env.example` 各复制一份为 `.env`，填写相同的数据库密码，再填写模型和 Embedding 配置。改变根目录端口时同步更新 BACK/.env 的 DB_URI 或 QDRANT_URL。

将 txt 放进 `data/raw`，运行：

```powershell
uv run gba-ingest
```

重复导入同名文件会更新对应片段，文件缩短后清理剩余旧片段。当前只处理该目录第一层的 UTF-8 txt。更换 Embedding 模型或维度后应使用新集合重新入库，不能混用不同模型的向量。

政策问题通过 `search_policy` 工具检索本地 Qdrant，再由原聊天 agent 生成答案。联网搜索工具保留在代码中，默认 `ENABLE_WEB_SEARCH=false`。当前 `COMPACT_TRIGGER_TOKENS` 沿用原来的 600000，可随实际模型上下文窗口调整。

## 直接测试聊天

在 Swagger 的 `POST /api/chat/stream` 输入：

```json
{
  "thread_id": "my-first-policy-chat",
  "workspace_id": "default_chat",
  "query": "广州硕士人才入户的年龄条件是什么？"
}
```

返回保留原 SSE 事件 `message`、`tool_call`、`tool_result`、`done`。同一 thread_id 继续追问；编辑重发、重新生成、版本切换、历史分页和停止生成接口也在 Swagger 中。

两条与前端展示有关的约定：

- 图的 `recursion_limit` 提到 60（`chat/service.py` 的 `chat_stream`）。默认 25 会在中间件自己的
  工具／模型限额生效之前先把整轮打断，回答只剩一句「服务节点异常」。60 步之后由
  `ToolCallLimitMiddleware` / `ModelCallLimitMiddleware` 接管，走到 `force_answer_node` 强行产出答案。
- 整轮没有任何 `message` 帧时（上面那种被截断的情况，或 `force_answer_node` 用 `ainvoke`
  一次性生成），`chat_stream` 会回读图的最终状态，把最后一条有内容的 AI 消息补发成一条完整的
  `message` 帧。不补的话前端只能看到来源、正文是空的。

历史接口（`POST /api/chat/history`）返回的消息现在带着这一轮的政策依据：

- 检索结果存在 ToolMessage 的 `artifact` 里，`_flatten_messages` 会把它挂到本轮最后一条回答的
  `sources` / `evidenceStatus` 上。前端刷新会话后仍能显示「依据」，不必重新检索。
- 模型偶尔会先说一句「我会在本地政策库中检索」再给正式回答。同一轮里连续的 AI 消息会合并成
  一条（ID 取最后一段），这样历史条数与前端拼出来的气泡一致，`message_id` 也能用于重新生成。

## 验证与学习资料

```powershell
uv run pytest -q
uv run python scripts/verify_learning_notes.py
```

回归测试连接本机 Docker 中的实际 PG/Qdrant，固定模型回复和向量，使用临时 thread/collection 并自动清理，不调用付费模型 API。真实模型联调结果单独记录在 [docs/validation.md](docs/validation.md)。

原始注释与 work/SQLite 学习材料说明见 [docs/learning/README.md](docs/learning/README.md)，迁移细节见 [docs/migration.md](docs/migration.md)，最新官方资料和锁定版本见 [docs/official-references-2026-10-22.md](docs/official-references-2026-10-22.md)。
