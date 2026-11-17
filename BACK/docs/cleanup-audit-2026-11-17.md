# 旧代码与逻辑审查（只读，2026-11-17）

未删除或修改运行代码、测试代码、配置、代码注释及学习档案。结论来自引用搜索、Python AST及局部只读检查，不把静态无引用当作所有动态路径的绝对证明。

## 可以优先考虑的小项

| 位置 | 发现 | 建议 |
|---|---|---|
| chat/state.py:10–12 | last_tool_result、compacted_messages仅在TypedDict定义，运行源码和测试未发现读写 | 可在下一次授权后移除字段；其中有学习注释，必须先汇报处理方法 |
| chat/compact_middleware.py:47–70、146 | 请求上下文保存workspace_id/workspace_path，但唯一读取点只使用前两个thread ID | 可精简上下文参数，但需同步service调用并保护相关注释；不是本次必做 |
| chat/exceptions.py:17 | WORKSPACE_DELETE_FAILED未发现调用，当前无工作区删除入口 | 可作为小范围删除候选，不能顺带删除仍在使用的WORKSPACE_NOT_FOUND/INVALID |
| chat/graph.py imports | content_to_text、ToolStrategy、ds_token、BaseModel、Field、ToolNode、TimeoutPolicy、RetryPolicy未在该模块运行代码中使用 | 可做独立的unused-import清理，先核对旁边学习说明，不执行自动批量修复 |
| chat/service.py imports | List/Dict/Any、BaseMessage、SystemMessage未使用 | 同上 |
| attachments/store.py、chat/tools.py、scripts/ingest.py | datetime/timezone、DEEPSEEK_MODEL、Path等局部未使用导入 | 低收益清理，不优先于资料与切分 |

## 历史兼容可以讨论，不应整块误删

- presentation.historical_runtime和前端runtimeFromHistory包含旧历史恢复兜底。若完全放弃旧测试历史，可进一步精简，但应先明确新消息必存runtime的约束，保留现有展示测试再作改动。
- recordToolEvent虽然有“兼容旧服务”的注释，ChatPage仍处理当前tool_call/tool_result事件，后端当前仍发送这些事件。不能仅因legacy字样就删除整个函数。
- ask_policy_question不是当前聊天入口，但源码明确用于单轮RAG与Agent对照。它没有业务调用不代表无用途；论文若保留此对照就保留。
- archive.py及compact_middleware仍用于真实长对话摘要归档；消息版本分支仍服务编辑、重发、重新生成。测试数据可以清理，不等于这些功能已经废弃。
- payment_error_handler名字像旧支付逻辑，但实际上注册为Agent异常处理器；可以另行改名，不能当死代码删除。
- workspace_id/default_chat仍贯穿会话、附件和数据库归属。旧work Agent已经归档，不能据此删除整个workspace体系。
- corpus_manifest仅作文件记录；本次更新为20份记录，不新增版本门禁。eval/legacy和docs/learning不参与日常执行且含学习材料，保持原样。

## 发现的一处实际错误

service.py在559、569、576、586、594、604附近引用CustomExceptionCode.INVALID_ARGUMENT，但当前类及其父类均未提供该属性。只读导入检查hasattr结果为False。进入相应非法版本/参数分支会先出现AttributeError，无法返回预期错误。该项应优先于装饰性清理修复，但本次未改代码；修改前应先说明错误码选择、涉及位置和注释保护方式。

## 不列为旧代码的现有限制

evaluate_node主要检查工具是否成功、结果是否为空，不验证具体证据是否回答问题；hybrid本身不以余弦阈值拒绝无关内容。这是当前证据判定能力的边界，不能通过删旧代码解决。切分修好后可用少量边界题人工检查最终回答。

## 注释保护

工作区baseline记录127个运行、前端及学习档案文件的原始SHA-256，并记录801条当前Python注释token。原始学习档案的40份文件、780条注释由已有verify_learning_notes.py另行检查。此次以文件字节完全一致作为保护标准，不只比较注释条数。数据库测试数据是否保留，不影响这项保护。
