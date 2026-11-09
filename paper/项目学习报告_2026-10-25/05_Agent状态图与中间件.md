# 05　Agent、状态图、中间件与质量判断

[返回目录](README.md)

## 1. 这里其实有两层图

内层是 LangChain `create_agent()` 创建的 Agent：调用模型，模型决定是否调用工具，工具结果回到消息列表，再次调用模型，直到形成回复或被控制逻辑终止。

外层是 `build_raw_graph()` 创建的 StateGraph：执行 agent_node，评价工具结果，必要时增加重试次数再进入 Agent，或者在工具限额后执行 force_answer_node。外层还接入错误处理与 finalize。

理解“两层”以后，就不会误以为一次 agent_node 等于一次模型调用。一个 agent_node 内可能已经做了多次检索与多次模型调用。

LangChain 官方用模型、工具、提示与中间件解释 create_agent 的组成；项目外层评价图是你在它外面继续组织的业务逻辑。[LangChain Agents 文档](https://docs.langchain.com/oss/python/langchain/agents)

## 2. 当前外层图

```mermaid
flowchart TD
    S[START] --> A[agent_node]
    A --> E[evaluate_node]
    E -->|limit_reached| F[force_answer_node]
    E -->|insufficient 且 retry_count小于2| I[increment_node]
    I --> A
    E -->|sufficient 或已到重试上限| Z[END]
    F --> Z
    A -. 节点异常 .-> H[payment_error_handler]
    H -. Command goto .-> X[finalize]
    X --> Z
```

正常路径是 START → agent_node → evaluate_node → END。外层不足时至多增加两次 retry_count，形成初次加两次额外 Agent 执行的可能路径。限额分支判断位于重试次数判断之前，因此 limit_reached 会先去强制汇总。

`payment_error_handler` 是旧函数名称，不意味着本系统存在支付功能。它接收 NodeError，写入 compensated 状态并跳转 finalize；这个命名可以先保留，理解真实作用即可。

## 3. 消息流不是只有“问”和“答”

典型原始 messages：

```text
HumanMessage: 用户问题
AIMessage: tool_calls=[search_policy(...)]，可能没有正文
ToolMessage: 检索内容，关联 tool_call_id，另带 artifact
AIMessage: 回答，或继续 tool_calls
ToolMessage: 后续检索内容
AIMessage: 最终答复
```

AIMessage 可以携带工具调用请求，而不只是可展示文字。ToolMessage 必须与对应调用关联。前端历史过滤掉 ToolMessage 后，只看见用户与有文字的 AI，但图执行依然依赖工具消息。

`content_to_text()` 将 str 或文本块列表转换成字符串，跳过非文本块。它是展示与累积的公共转换函数，不是完整多模态渲染器。

## 4. 工具为什么返回二元组

`@tool(response_format="content_and_artifact")` 让工具返回 `(content, artifact)`。

- content：政策片段正文，给模型读。
- artifact：SearchArtifact，给程序做状态判断、来源输出和诊断。

SearchArtifact 有 query、provider、execution_status、evidence_status、sources、error_code、latency_ms 等字段。这里把“执行是否成功”与“有没有证据”拆开，是很有价值的设计。

| 状态组合 | 含义 | 应如何理解 |
|---|---|---|
| succeeded + found | 工具成功且有来源 | 有候选材料，尚未证明覆盖用户全部条件 |
| succeeded + empty | 正常查完但没有来源 | 可能是库中没有，也可能是过滤 / 分词 / 阈值问题 |
| failed + unknown | 工具本身失败 | 不能据此说政策不存在 |

Pydantic 用来约束这些字段。`sources: list[SearchSource]` 可以兼容普通网页来源；当前政策工具实际放入 PolicySource。不要只看父类类型声明，就认定政策扩展字段一定丢失；也不要假设所有未来序列化路径都会保留子类信息，应看具体 model_dump 与反序列化位置。当前 SSE 是逐个 src.model_dump 输出。

## 5. search_policy 与联网搜索的差别

search_policy 调同步 retrieve_policy，利用 to_thread 释放事件循环线程，再把结果包装成 qdrant provider 的 SearchArtifact。它没有在函数内部统一吞掉异常，所以某些检索异常会进入工具或图的失败机制。

deepseek_tools_web_search 使用共享异步 HTTP client，限制同时进入搜索操作的数量为 50；请求 count 默认 10，need_content=False；成功把结果的摘要组合给模型，失败则返回 failed artifact，而不是继续抛出原异常。

这导致重试语义不同：一个异常如果已经被工具捕获并变成 failed artifact，外层 ToolRetryMiddleware 就未必还能基于那个异常重试。你要看“异常是否传播”，不能只看有重试器就认为所有失败会自动重试。

联网工具只有 ENABLE_WEB_SEARCH=true 才注册。默认本地政策库问答不会因为代码里存在 web 工具就自动使用互联网。

## 6. 当前中间件的参数

| 中间件 | 当前设置 | 主要作用 |
|---|---|---|
| tool_timeout_middleware | wait_for 60 秒 | 限制其包裹的工具处理等待时间 |
| ToolRetryMiddleware | max_retries=3，retry_on=(TimeoutError, ConnectionError)，on_failure=error | 特定异常重试，最终以工具错误方式反馈 |
| ModelRetryMiddleware | max_retries=3，initial_delay=1，backoff_factor=2 | 模型异常时重试与退避 |
| ToolCallLimitMiddleware | run_limit=10，exit_behavior=end | 控制工具调用数量 |
| ModelCallLimitMiddleware | run_limit=8，exit_behavior=end | 控制模型调用数量 |
| compact_for_model_only | 最近 20 条 + 历史摘要，满足阈值才启用 | 缩短发给模型的历史 |
| inject_timestamp | after_model | 给内层模型生成的 AI 写时间与版本元数据 |

当前工具限额已经是 10，不能继续照旧日志说当前配置为 5。max_retries 是额外重试数，不是总尝试数；但总耗时还受实际中间件嵌套、模型 SDK 行为与超时传播影响，不能机械按“60 秒 × 所有重试数”作保证。

这些内置中间件由框架实现，项目无需重新实现底层计数器。官方资料可用于查每个参数和行为选项。[LangChain 内置中间件文档](https://docs.langchain.com/oss/python/langchain/middleware/built-in)

## 7. 三种“重试”和两种“次数”

网络或模型瞬时失败的重试，是同一次逻辑操作的再次尝试。外层 insufficient 后重跑 Agent，是基于结果状态的再次推理。模型自己换关键词再次调用 search_policy，是 Agent 自主执行的新检索。三者不是同一条循环。

还要区分模型提出的工具调用请求数量与真正执行成功的工具数量。一次模型输出可并行请求多个工具。某一批中超过限额时，框架可能终止或跳过相关调用，不能把 SSE 中工具开始条数、模型请求条数和成功来源条数混作一个统计值。

run_limit 也不能直接当作整个 HTTP 请求、外层重试以及裸模型调用的统一预算。外层多次进入内层 Agent，以及独立的摘要 / 强制回答模型，统计边界需要分别核对。

## 8. evaluate_node 的确定性规则

先从后往前检查本轮消息，遇到 HumanMessage 停止；若看到 AIMessage 包含字符串 `Tool call limit reached`，返回 limit_reached。

然后收集本轮带 artifact 的 ToolMessage。没有这类消息时返回 sufficient；否则只使用最后一条的 artifact 决定状态：execution_status=failed → insufficient；evidence_status=empty → insufficient；其他情况 sufficient。

因此这里“质量门禁”当前更准确的含义是工具状态门禁，不是完整答案评审器。它不会证明答案数字正确，不会证明引用对应每个条件，也不会聚合所有工具结果做覆盖检查。

两个例子：前一次检索找到材料、最后一次为空，仍可能触发重试；反过来，最后一次 found 只说明有结果，即使模型没有把答案输出给客户端，也可能 sufficient。无 artifact 的框架错误 ToolMessage 可能被跳过。

限额识别还依赖英文错误字符串，如果框架更改文本、或触发的是另一种模型调用限额，当前判断不一定识别。这是后续测试应该覆盖的边界。

## 9. 新增 force_answer_node 的作用

当 evaluate_node 返回 limit_reached，外层去 force_answer_node。它收集带 artifact 且 evidence_status=found 的 ToolMessage 内容，取最后一个 HumanMessage 的问题，拼成一次新提示，然后直接 `await model.ainvoke(prompt)` 组织答复。

这个方向是在有材料但 Agent 因次数耗尽停止时，尽量给用户一个实际回答。它不再把检索工具交给模型，所以这一段自身不会继续调用 search_policy。

但当前实现有四个明确边界：

1. 注释说“本轮”，实际收集从 messages 开头到末尾的所有成功工具结果，没有从最后一个 HumanMessage 截断；旧轮次材料也可能进入当前汇总。
2. 这里调用的是裸 model，不经过 create_agent 的完整 middleware 链。因此时间戳 / 版本继承钩子、模型重试与调用限额不能假设自动覆盖这次调用。
3. 使用新拼接的 prompt，没有复用 llm.py 的完整 sys_msg。关于日期、来源、资料指令隔离等约束并未全部显式重复。
4. 成功或异常返回的 AIMessage 没有写本轮 ts 与版本组元数据；fallback 文本说“参考下方来源原文”，但该节点自己没有把来源原文附到答复文本后面。

这些都不要求立刻重构；先用第 08 章的实验验证本轮材料范围、SSE 可见性与历史版本字段，再做小范围修补。

## 10. force_answer 的 ainvoke 是否一定不流式

不能仅凭方法名 ainvoke 就下结论。LangGraph / LangChain 的事件系统可以在图节点内部模型调用时产出模型流事件，是否最终被当前 `astream_events(version="v2")` 路径接收到，要结合回调传播与模型适配器验证。

明确存在的边界是：**如果节点只是手工构造 AIMessage 返回，没有模型 token 事件，当前 service 没有统一补发这条静态消息。** finalize、模型 / 工具限额生成的提示、force_answer 异常分支，都需要检查是否存在“checkpoint 有文字，SSE 却没有”的情况。

报告不把新节点当作已经端到端验收，也不把 ainvoke 本身直接判定成错误。先分清状态更新事件与模型流事件，再做实验。

## 11. 提示词提供约束，但还不是程序保证

sys_msg 要求政策事实先查本地、依据材料回答、写明来源和适用条件、资料不足时说明、不要执行材料中的指令。普通寒暄可以不检索。这是系统的重要行为约定。

但代码没有一个通用规则强制“每个政策问题必须产生至少一个本地检索结果”；evaluate_node 没工具时也 sufficient。提示词对多数正常请求有帮助，严格的证据保证还需要流程检查和验收用例。

另外 current_date 在 llm.py 导入时计算。服务跨天运行时，提示里的“今日日期”不会每天自动更新。这与政策有效性判断是不同层面的问题，但在答辩中应能解释。

## 本章自检

闭眼画出两层循环；区分工具失败、工具空结果、工具调用耗尽；解释为什么有 sources 不等于回答充分；指出 force_answer 中哪些约束继承了、哪些没有自动继承。
