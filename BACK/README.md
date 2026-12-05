# 粤港澳大湾区青年就业政策智能问答系统 · 后端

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
  data/raw/                  # 当前80份青年就业政策TXT
  tests/                     # 实际数据库回归检查
  docs/learning/             # 原始学习档案、哈希与注释位置清单
```

## 首次配置与文档导入

本次已迁入原项目实际使用的模型名称、服务地址和 API Key。只迁入聊天和 Embedding 必需项；旧数据库地址、OSS 等无关密钥不迁移。密钥只在本机 `.env` 中，不进入代码或说明文档。

其他机器部署时，从根目录和 BACK 的 `.env.example` 各复制一份为 `.env`，填写相同的数据库密码，再填写模型和 Embedding 配置。改变根目录端口时同步更新 BACK/.env 的 DB_URI 或 QDRANT_URL。

2026-11-17曾将活动资料缩为20份，原100份在项目外归档。2026-11-18已扩至80份并同步默认集合，共884块；当前来源、时效和适用限制见 [data/collection_review_to80-2026-11-18.md](data/collection_review_to80-2026-11-18.md)。下次修改政策后，核对原文和题库，再手动运行：

```powershell
uv run gba-ingest
```

`gba-ingest`的main入口会删除已有集合后整库重建，并非增量导入。现在会先检查TXT非空且可读、元数据一一对应、必填字段完整、document_id不重复，再进入原有重建步骤；校验失败不删除集合。无需维护固定corpus_id或同步历史哈希清单。当前只处理该目录第一层的 UTF-8 txt。更换 Embedding 模型或维度后应使用新集合重新入库，不能混用不同模型的向量。

政策问题通过 `search_policy` 工具检索本地 Qdrant，再由原聊天 agent 生成答案。联网搜索工具保留在代码中，默认 `ENABLE_WEB_SEARCH=false`。当前 `COMPACT_TRIGGER_TOKENS` 沿用原来的 600000，可随实际模型上下文窗口调整。

## 直接测试聊天

在 Swagger 的 `POST /api/chat/stream` 输入：

```json
{
  "thread_id": "my-first-policy-chat",
  "workspace_id": "default_chat",
  "query": "广州高校毕业生灵活就业社保补贴的申请条件是什么？"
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
```

数据库回归测试使用真实PostgreSQL及固定模型回复，测试后清理临时对话。检索实测统一使用eval/run_hit3.py，默认pytest不调用真实Embedding或回答模型。新题库及实测方法见 [eval/README.md](eval/README.md)，不能把离线单测通过当成语义质量分数。真实模型联调结果单独记录在 [docs/validation.md](docs/validation.md)。

原始注释与 work/SQLite 学习材料说明见 [docs/learning/README.md](docs/learning/README.md)，迁移细节见 [docs/migration.md](docs/migration.md)，最新官方资料和锁定版本见 [docs/official-references-2026-10-22.md](docs/official-references-2026-10-22.md)。

## 青年就业版本的边界

默认工作区仍为`default_chat`。旧测试对话已按授权清理，不新增旧业务兼容工作区。共同约束位于`policy_scope.py`，Agent、单轮基准及兜底回答均沿用；兜底工具材料只取当前用户轮，避免旧轮证据混入。检索仅按metadata指定的现行状态过滤，不检查固定corpus_id、不额外计数。`corpus.py`只负责入库前的基本文件检查；历史`corpus_manifest.json`作为采集记录保留，不参与入库和问答门禁。政策文件修改后由你自行复核并重建集合。金额、期限、申请人、区县和毕业年限仍需结合原文判断；当前没有硬编码城市过滤。原学习注释、学习档案和旧实验成绩保留；毕业材料未改。


当前80份资料、884个索引块及104问题库见[data/README.md](data/README.md)和[复核报告](docs/retrieval-review-2026-11-18.md)。默认检索为hybrid（dense＋BM25，经DBSF融合，每路20候选、返回Top3）；dense作为对照模式保留。当前评测入口及结果见[eval/README.md](eval/README.md)；政策自动发现与人工审核仅输出[设计报告](docs/policy-update-design-2026-11-18.md)，尚未实现。
