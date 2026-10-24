# 验证记录（2026-10-22）

实际环境：Windows、Python 3.13.13、Docker Desktop Engine 29.8.0。依赖版本见同目录 `official-references-2026-10-22.md` 与 `../uv.lock`。

## 已通过的检查

| 检查 | 结果 |
| --- | --- |
| 锁定依赖安装 | 75 个解析包，项目在原 `.venv` 中以 editable 模式安装 |
| 源码编译和应用导入 | 通过，默认工具列表为 `search_policy` |
| 自动回归测试 | `5 passed in 9.45s`，使用真实 PostgreSQL/Qdrant |
| 原始学习档案 | 40 个原始文件、780 条 Python 注释，SHA-256 全部一致；迁移时也检查旧项目文件没有变化 |
| Docker | 新项目 `gba-policy-postgres-1`、`gba-policy-qdrant-1` 正常启动，使用独立命名卷 |
| 文档入库 | 实际调用原 Embedding 服务，广州文件 7 个片段、深圳文件 8 个片段，共 15 个 |
| 直接检索 | 广州硕士入户问题命中 `guangzhou_policy.txt`，上下文非空 |
| Windows/PyCharm 启动入口 | 从不同工作目录运行 `BACK/main.py`，成功启动并连接 PG |
| HTTP 文档和健康 | `/docs`、`/openapi.json`、`/health` 均为 200，PG/Qdrant 均为 ok |
| 请求校验 | 不存在工作区返回 404；携带旧 `mode=work` 返回 422 |
| 实际模型问答 | 使用现有 DeepSeek 配置，实际执行 `tool_call → tool_result → message → done`，无 SSE error |
| 历史持久化 | 真实问答后读回 2 条用户/助手消息，均有稳定 messageId |
| 测试清理 | 自动回归中的临时 thread/collection、真实联调会话均已删除；联调服务已停止，端口留给 PyCharm |

自动回归覆盖：流式文本、中断后部分回复写回检查点、分页、编辑重发、版本切换、重新生成的分支参数、并发版本号分配、重命名、置顶、标题查询、消息归档、会话删除、移除 work API、长段落完整切块、Qdrant 重复入库和文件缩短后的旧片段清理。

真实模型联调用于验证技术链路能运行，不等于对所存政策的现行有效性进行法律核验。现有两份文档均来自旧项目，来源和日期未自行改写。

## 复现

在 BACK 目录：

```powershell
uv run pytest -q
uv run python scripts/verify_learning_notes.py
uv run python main.py
```

在 Swagger 调用 `POST /api/chat/stream`，使用 `default_chat` 工作区和新的 thread_id。真实问答会调用你配置的模型和 Embedding API；自动回归则使用固定模型与向量。
