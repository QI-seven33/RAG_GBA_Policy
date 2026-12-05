# 续答能力：拆分为「状态查询」与「按 id 读原文」两个工具

日期：2026-11-19。范围：一套待评审的实现方案，尚未改任何代码。交给 codex 审的是**设计是否成立、边界是否漏了**，不是文风。

## 1. 背景与目标

会话 `a07e34e4…` 暴露的问题：检索成功后用户中断，子图的 ToolMessage 没有并入父图，续答那一轮既没有工具调用、也没有证据，模型只能凭记忆编出「展翅」等细节，界面也无来源可显示。

前两轮讨论过的方案都不采纳：

| 方案 | 不采纳的原因 |
|---|---|
| 停止时把子图消息拷回父图 | 要处理当前轮定位、leaf 判断、tool_call 配对、消息 ID 去重、compaction 冲突，风险高 |
| 停止后按原问题「重新生成」 | 语义是重答，不是继续；会换版本、丢掉已写内容 |
| 中间件每轮注入一段状态文本 | 由系统替模型判断「要不要知道」，且正文无法恢复 |

**目标**：给模型两个可自主调用的工具，让它自己决定——上一轮发生了什么、要不要信任那批旧片段、要不要读原文、读到什么程度、不够时再检索。

**非目标**（明确不做）：不新增循环、不改子图结构、不合并消息、不建记忆库、不重建双索引、不按 document_id 读整篇、不改前端。

## 2. 结论

**可行，且不需要新增循环。** 现有 `create_agent` 的 模型↔工具 循环（`ToolCallLimitMiddleware(run_limit=10)` / `ModelCallLimitMiddleware(run_limit=8)`）足以支撑 A→B→补检索→作答这条多步路径。增加的只是两个工具，不是一套编排。

**为什么按 chunk 读、不读整篇**：向量是按 chunk 建的，chunk 是检索与引用的基本单位；读整篇会越过切分边界、破坏 `chunk_id` 的语义，还会一次性灌入上千字。继续沿用 chunk 粒度。

## 3. 工具 A：`get_previous_turn_state`

### 签名

```python
@tool(response_format="content_and_artifact")
async def get_previous_turn_state(runtime: ToolRuntime, turns_back: int = 1) -> tuple[str, SearchArtifact]:
    """回看前面某一轮问答执行了什么：问了什么、检索了哪些词、命中哪些块、有没有答完、已经写出哪些内容。

    用户说“继续”“接着说”“刚才没说完”“你继续往下写”，或需要确认上一轮到底查过什么时调用。
    本工具只返回执行记录和已有文字，不返回政策原文；要正文请用返回里的 chunk_id 调 read_policy_chunk。
    """
```

- `turns_back`：1 = 上一轮，2 = 上上轮，以此类推。建议上限 5，越界返回明确提示，不抛异常。
- 工具只读 `runtime.state["messages"]`（图状态里的完整历史，不受 `compact_for_model_only` 的临时压缩影响）。

### 返回内容（模型阅读的 content）

```
【回看第 1 轮之前的那一轮】
问题：那要是去香港呢
状态：生成被中断（未答完，已输出 72 字）
检索记录：共 2 次
  1. query=内地青年去香港工作有什么支持 | 完成 | 命中 3 块
  2. query=香港 就业 计划 | 完成 | 命中 3 块
去重后可用的原文块（共 3 个）：
  gd_hk_youth_employment_2026_0 |《大湾区青年就业计划常见问题》| 香港 | 常见问题
  gd_hk_youth_employment_2026_1 |《大湾区青年就业计划常见问题》| 香港 | 申请资格
  gd_hk_youth_employment_2026_2 |《大湾区青年就业计划常见问题》| 香港 | 补贴标准

【上一轮已输出但未完成的正文】
……如果把类似

【说明】
以上正文是待续内容，不是依据。其中的政策项目、金额、资格、流程须以 read_policy_chunk
或 search_policy 返回的原文为准，不得凭本段记忆补充。
```

### 关键设计点

1. **正文给全文，不截断到几十字**（按用户要求）。只保留一个 4000 字的安全上限，超限时明确写「以下为前 4000 字」，避免异常长的输出撑爆上下文。
2. **只在状态非 `done` 时输出正文**。`done` 的那一轮，回答本身就是历史里的 AIMessage，没必要重复。此时只报状态与检索记录。
3. **`chunk_id` 必须原样、逐行、完整打印**，不能表格化、不能省略、不能只给标题。这是整个方案最脆的一环：模型拿不到准确 id，B 就废了；id 长得像 `gd_hk_youth_employment_2026_0`，省略或换格式会让模型自己编。
4. **不返回正文**。A 的用途是让模型判断方向对不对——把 `query` 和命中文档的标题放在一起，模型就能看出「问的是内地人去香港，命中的却是香港青年来内地」这类方向偏差，从而决定重查。
5. **数据来源**：
   - 首选 `HumanMessage.additional_kwargs["presentation"]`（`runtime.steps[].query/sources/evidence`、`text`、`status`），由 `service.py:820 _save_turn_presentation` 在每条终止路径写入。
   - 缺 `presentation` 时（旧会话、分支切换）退回 `presentation.py:67 historical_runtime(messages)`，它从 ToolMessage 的 artifact 还原 steps。该函数已是生产路径（`service.py` 的历史回放用它），说明 artifact 能从 checkpoint 还原。
   - 两条路都拿不到 → 明确说「没有执行记录，请重新检索」，不要假装知道。
6. **Artifact**：`provider="previous_turn"`、`query="回看第 N 轮执行状态"`、`execution_status="succeeded"`、`evidence_status="unknown"`、`sources=[]`。
   - 用 `unknown` 而不是 `empty`：`empty` 会触发 `evaluate_node` 的「搜索未找到结果，请换关键词重试」，语义不对。
   - `sources=[]` 是刻意的：A 不提供证据，不能让它出现在本轮的来源列表里。

## 4. 工具 B：`read_policy_chunk`

### 签名

```python
@tool(response_format="content_and_artifact")
async def read_policy_chunk(chunk_ids: list[str]) -> tuple[str, SearchArtifact]:
    """按 chunk_id 读取已入库政策的原文块。id 来自 get_previous_turn_state 或此前检索结果，
    形如 gd_hk_youth_employment_2026_0；不要在不知道 id 时调用，也不要自己拼 id。
    需要按主题找政策请用 search_policy。"""
```

### 返回内容

每个 id 一段：序号、`chunk_id`、标题、适用城市、章节、发文字号、状态（现行/其他）、有效期、原文 URL、正文（单块截断 800 字）。

找不到的 id 单独列一段：

```
【未找到】xxx_9：该块不存在（可能来自其他会话，或索引已重建）。请改用 search_policy 按主题检索。
```

### 关键设计点

1. **精确匹配，不做模糊匹配**：`uuid5(NAMESPACE_URL, chunk_id)` 是入库时的 point id（`scripts/ingest.py:782`），所以命中就是同一个块，不会因为检索参数变化而拿到别的片段。
2. **一次最多 5 个 id**，超出时截断并在返回里明说「只读取了前 5 个」。不静默丢。
3. **入参清洗**：去空白、去引号、去首尾逗号；去重；空串忽略。模型偶尔会带引号或逗号。
4. **不校验是否现行**：状态字段照实返回，是否可用由模型按提示词判断。工具不做政策结论。
5. **Artifact**：`provider="qdrant_by_id"`、`query="读取 N 个政策原文块"`、`execution_status="succeeded"`、`evidence_status="found" if 有命中 else "unknown"`、`sources=[PolicySource...]`。
   - 带 `sources` 是有意的，两条链路都吃它：实时链路在 `service.py:1007` 判断 `isinstance(artifact, SearchArtifact) and artifact.sources` 后才下发 `tool_result.sources`；历史回放在 `service.py:353-360` 按 ToolMessage 的 `artifact` 汇总 `turn_sources`。于是续答这一轮也会有来源可显示，**不需要改 `sourcesVisible` 的前后端逻辑**。
   - 因此 artifact 必须返回 **`SearchArtifact` 实例，不能是 dict**：`isinstance` 判断不过，来源就不会下发；`evaluate_node` 里 `artifact.execution_status` 也会直接抛 AttributeError。
6. **底层函数**放 `rag.py`，不把 Qdrant 细节写进 tools：

```python
def read_chunks_by_id(chunk_ids: list[str]) -> dict[str, dict]:
    """按 chunk_id 回读原文块，不走向量检索。返回 {chunk_id: payload}。"""
```

已实测：`qdrant.retrieve(ids=[uuid5(NAMESPACE_URL, cid)])` 能取回同一块，`payload["text"]` 为原文（入库时的规范文本，已繁转简）。

## 5. id 传递契约（写进两个工具的 docstring，也要写进提示词）

1. A 打印的 id 是**唯一合法来源**；
2. B 只接受原样字符串，不做「差不多就行」的匹配；
3. B 未命中必须显式报错，不能返回空正文让模型以为是「没有这条政策」；
4. 模型不得自己拼 id、不得把标题当 id。

## 6. 代码触点

| 文件 | 位置 | 改动 |
|---|---|---|
| `services/rag.py` | 顶部导入 | `+ from uuid import NAMESPACE_URL, uuid5` |
| `services/rag.py` | `retrieve_policy`（第 38 行）之前 | `+ read_chunks_by_id()`，约 15 行 |
| `chat/tools.py` | 第 5 行导入 | `+ PolicySource`；`+ ToolRuntime`；`+ content_to_text` |
| `chat/tools.py` | 文件末尾 | `+ get_previous_turn_state`、`+ read_policy_chunk` |
| `chat/graph.py` | 第 20 行导入 | `+ 两个工具` |
| `chat/graph.py` | 第 30 行 `tools = [...]` | `+ 两个工具` |
| `chat/graph.py` | 第 83 行 `recent_tools` 过滤 | A 加入排除条件（见下） |
| `policy_scope.py` | 第 11–14 行【意图路由】 | `+ 2 条规则`（见第 7 节） |
| `presentation.py` | 不改 | `tool_finished` 会用 artifact 的 `query` 覆盖卡片副标题 |
| `service.py` | 不改 | `turn_sources` 自动统计 B 的 sources |
| `evaluate_node` 其余逻辑 | 不改 | 两个工具都用 `SearchArtifact`，字段齐全 |

**第 83 行建议**：把 A 也排除出证据统计，和 `read_attachment` 同一处。

```python
if isinstance(msg, ToolMessage) and getattr(msg, "artifact", None) and msg.name not in {"read_attachment", "get_previous_turn_state"}:
```

理由：A 不提供证据。若不排除，模型只调 A 就作答时，`evidence_status="unknown"` 会被当成「已检索过、判定为足够」，语义上把「查了状态」记成了「查了政策」。B 必须保留在统计里，它确实是证据。

## 7. 提示词改动（`policy_scope.py`【意图路由与工具调用】）

```
4. 用户说“继续”“接着说”或要求接着上一轮被打断的回答时，先调用 get_previous_turn_state
   回看上一轮的问题、检索记录和已写内容；需要原文时用其中列出的 chunk_id 调 read_policy_chunk；
   两者都不够再调 search_policy，仍不够且已开启联网时再用联网工具。
5. 上一轮已输出的文字只是待续内容，不是依据；政策项目、金额、资格、流程必须来自
   read_policy_chunk 或 search_policy 返回的原文，不得凭记忆或凭旧片段标题补充。
```

第 4 条与现有「政策类问题必须优先调用 search_policy」不冲突：A、B 都属于取证动作，只是粒度不同。

## 8. 循环预算

一次「继续」的典型路径：

| 步 | 动作 | 模型调用 | 工具调用 |
|---|---|---|---|
| 1 | 读到「继续」，调 A | 1 | 1 |
| 2 | 看 A，判断方向 | 1 | — |
| 3 | 调 B 读 2~4 块 | 1 | 1 |
| 4 | 判断是否够，不够调 search_policy | 1 | 1 |
| 5 | 作答 | 1 | — |
| 合计 | | 4~5 | 3~4 |

上限是 8 次模型调用 / 10 次工具调用，日常够用。**余量不大**：若 `evaluate_node` 判 `insufficient` 触发 `increment_node` 重试，会再吃 1~2 次模型调用，可能触顶后落到 `force_answer_node`（那个兜底只用本轮工具结果、不再调工具）。这是可接受的降级，但要知道它的存在。

## 9. 验收场景

| 场景 | 期望 |
|---|---|
| 检索成功 → 中断 → “继续” | 调 A；A 给出上一轮问题与 3 个 id；调 B 读其中若干块；答案带来源 |
| 中断时工具尚未返回 | A 明确「没有检索记录」；模型直接调 search_policy |
| “继续”之后再“继续” | A 用 `turns_back=2` 找回最初被中断的那一轮 |
| 模型传了错误 id | B 明确报「该块不存在，请改用 search_policy」 |
| 上一轮已完整结束 | A 返回 `done` 且不重复正文；模型按新问题处理 |
| 老会话（无 presentation） | 退回 `historical_runtime`；仍拿不到则明确报无记录 |

## 10. 风险与已知限制

1. **模型编 id**：最脆的点。靠 docstring + 显式报错兜底，B 不做模糊匹配。
2. **上下文膨胀**：A 带完整正文 + B 读 4 块 ≈ 3000~4000 字/轮；连续多次「继续」会累积。
3. **索引重建后 id 指向的内容可能变**：`chunk_id` 是 `document_id_序号`，底层 UUID 由这个字符串确定，所以重建后同一个 id 仍能读到**块**，但第 i 块的正文可能已经变了（切分规则或归一化规则一改就会变）。风险不是「报不存在」，而是**静默读到不同内容**。B 的返回必须注明「读取的是当前索引中的片段，不承诺是当时检索到的历史快照」。
4. **模型跳过 A 直接作答**：退化为当前行为，不会更坏；靠提示词第 4/5 条压制。
5. **A 读的是展示记录**：`presentation` 的定位是展示日志。用它做「发生了什么」的事实源是贴合的；但正文必须来自 Qdrant，不能从 `presentation` 里取（那里也没有正文）。

## 11. 待评审的开放问题

1. 第 6 节把 A 排除出 `recent_tools` 是否合理？还是应该让它保持在场、只把 `evidence_status` 设成 `unknown`？
2. A 里完整正文的安全上限取 4000 字合适吗？是否该按 token 计（项目里已有 `ds_token`）？
3. `turns_back` 上限取 5 还是 3？越界时返回一句提示即可，还是要明确告诉模型「历史里只有 N 轮」？
4. B 是否要一并返回 `scope_note`（适用提醒，如「单位补贴不等于个人可领」）与 `verified_at`？会增加长度，但对判断有效性有用。
5. 索引重建后旧 id 失效，是否要在 A 的输出里带上「该轮检索时间」，让模型自己判断片段是否过期？
6. 是否需要给 A/B 加结果缓存（同一轮重复调用同一批 id）？暂定不做，请评审确认。

## 12. 实施记录（2026-11-19 16:45，按评审报告修正后落地）

本节记录实际写进代码的版本，与第 6~8 节的初稿有三处不同，均为评审报告指出的问题。

**改动的文件**

| 文件 | 内容 |
|---|---|
| `chat/tool_results.py` | `SearchArtifact` 增加 `task_note`（任务级说明，不算证据）；`PolicySource` 增加 `effective_from`/`verified_at`/`scope_note`/`document_type`，并注明 `artifact.sources` 在序列化后会丢 `chunk_id` |
| `services/rag.py` | 新增 `read_chunks_by_id()`（`uuid5 → retrieve → payload`，按 payload 自报的 chunk_id 匹配）；检索上下文头部增加 `块ID：…`；`PolicySource` 补填核验日期与适用提醒 |
| `chat/tools.py` | 新增 A `get_previous_turn_state`（元数据 + 块ID，无正文）、B `read_policy_chunk`（整块返回，不截断单块，最多 5 块） |
| `chat/graph.py` | 注册两个工具；`EVIDENCE_EXEMPT_TOOLS` 排除 A；`read_policy_chunk` 全未命中时换用「改用 search_policy」提示；`force_answer_node` 读取 `task_note` 单列为【任务状态】 |
| `policy_scope.py` | 第 4 条统一续答口径，第 5 条写入简短进度说明的节奏要求 |

**与初稿的三处修正**

1. **A 不带政策正文**（初稿要求带完整正文）。理由：正文喂回半句会继承幻觉，正文改由 B 按 ID 精确回读；A 只回答「发生了什么、查到过哪些块」。用户确认的「带完整」落到 B——单块整块返回，不截断。
2. **id 契约统一为「只能来自工具输出」**。`search_policy` 的上下文现在也打印 `块ID`，所以 B 不限于续答场景；但 id 一律不许模型推断。
3. **`chunk_id` 的失效语义改正**：不是「重建后失效」，而是「重建后可能指向不同内容」。真正的问题是旧会话 checkpoint 里的 `artifact.sources` 序列化后**没有 chunk_id**（实测复现），所以 A 必须优先读 `presentation`，fallback 允许缺 id 并降级为「用 search_policy 重检」。

**验收状态**：`pytest tests -q` 148 passed / 3 skipped；A/B 的本地探针（真实 Qdrant 回读、无 presentation 的旧会话还原、`turns_back` 越界、B 全未命中、只调 A 的门禁判定）均通过。未经真实模型验证「模型会不会主动调用 A」，这一步留给用户验收。
