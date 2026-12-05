# 续答双工具方案评审与 Umi 式交替输出评估

日期：2026-11-19。评审对象：[continuation-tools-design-2026-11-19.md](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/docs/continuation-tools-design-2026-11-19.md)。本次读取当前项目和保存的Umi原始代码，运行纯本地SDK验证；只新增本报告，不实施方案，不修改代码、学习注释、政策资料或索引。

**结论：双工具方案可行，符合“模型主动了解状态，再决定下一步”的目标；无需换框架或新增Agent循环。但原稿有几项会影响正确性的遗漏，建议修正后再实施。Umi式“简短说明→工具→结果判断→工具→最终总结”也能由现有create_agent承载。先做提示词层面的自然交替即可，不必追求严格的一段正文配一次工具。**

## 1. 成立的部分

工具A读取已有执行记录，不额外存政策正文；工具B从现有Qdrant按ID读片段，不调用Embedding。两者职责清楚，也不要求停止时合并子图消息。

当前[graph.py](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/graph.py:226)已经使用create_agent，其内部就是模型与工具的循环。工具结果回来后，模型能继续选择工具或结束作答。ToolRuntime也支持读取图状态，参数会由框架注入，不需要模型提供。[LangChain Agent文档](https://docs.langchain.com/oss/python/langchain/agents)、[工具状态访问文档](https://docs.langchain.com/oss/python/langchain/tools)

本机纯本地验证确认：即使中间件给模型只保留较短的消息视图，工具仍能从runtime.state读到未被临时压缩掉的历史metadata。因此A复用presentation的路线成立。它不是恢复被取消的原执行，而是在新一轮里根据历史状态继续同一项任务。

按块读取也适合当前规模。不过原稿中“读整篇会破坏chunk_id语义”的理由过强：读取整篇不必然破坏块级引用。这里选择按块，是为了控制输入长度、精确定位和复用现有来源结构，不是框架禁止按文档阅读。

## 2. 实施前应修正的关键问题

### 2.1 稳定ID不保证内容没有改变

原稿说“重切分后旧ID全部失效、B会报不存在”，这个判断不成立。

当前ID由document_id和块序号组成，底层UUID又由该字符串确定。索引重建后，同一个`document_id_0`仍会得到同一个UUID，但第0块的内容可能已经变化。更危险的情况是**成功读到了不同内容，且没有任何未命中提示**。即使切分算法没改，政策正文或繁简转换规则变化，也可能影响块内容与边界。见[ingest.py](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/scripts/ingest.py:782)。

毕业设计不必引入历史版本库。最轻的修正是明确B的契约：**“读取当前索引中该ID对应的片段，不承诺恢复当时检索到的历史快照。”** A称“历史命中块”，不要直接称“仍可用的原文块”；B返回当前标题、状态、核验日期、适用提醒和正文，模型据此重新判断。检索时间可以辅助理解先后，但不能证明内容没变。若以后确实需要确认是否同一版内容，再考虑内容哈希。

### 2.2 B不要把正常片段机械截断到800字

现有切分默认上限1200字符，B截到800字可能正好丢掉后面的例外、申请主体或不得叠加条件；同时artifact却仍标found，容易让模型拿残缺条件下结论。

建议完整返回已切好的单块，日常读取1—3块、最多5块。若确需总长度上限，按完整块控制数量，并列出本次没有读取的ID，避免在条款中间切断。输出应注明这是入库规范文本，可能已经繁转简；官方原标题、链接继续保留。

### 2.3 A排除出证据统计合理，但排除后并不会自动获得证据保障

原稿在这里少算了一层：现有[evaluate_node](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/graph.py:60)在recent_tools为空时也返回sufficient；unknown同样不进入空结果重试。

因此：

- A保持`unknown + sources=[]`并从政策证据统计中排除，是合理的职责划分。
- 这不能保证“只调A就输出具体政策”的情况会被程序拦住。用户只问“刚才发生了什么”，A本来就足够；不能简单强制A后面必须调B。
- **B正常查询但一个块都没找到，应返回empty，而非unknown**；数据库故障才是execution_status=failed、evidence_status=unknown。部分命中可为found，但必须列明缺失ID。

初版保留提示词驱动即可，明确其是软约束；不要把这次改动描述成已经实现确定性的答案证据校验。

### 2.4 老会话fallback能还原工具记录，不代表一定能还原chunk_id

本次发现了原稿尚未覆盖的序列化问题。[SearchArtifact.sources](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/tool_results.py:12)声明为SearchSource列表，而chunk_id等政策字段定义在子类PolicySource中。

纯本地样例结果：

```text
运行时：artifact.sources[0] 是 PolicySource，包含 chunk_id。
artifact.model_dump()：sources只剩 url、title、summary。
JsonPlusSerializer往返后：ToolMessage.artifact成为dict，样例中没有chunk_id。
```

所以“artifact能从checkpoint读回”不足以证明ID还在。首选presentation正确：现有[source_data](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/presentation.py:11)逐个序列化source，能保留PolicySource字段。fallback须兼容dict和对象，并允许只有查询词、标题、URL而没有ID；缺ID时明确告知改用主题检索，不能反推或拼造ID。

这次验证针对本机序列化样例，不代表所有历史记录都存在同样问题。初版可以接受老记录缺ID时降级，不必为了兼容旧测试聊天立即迁移数据库或重构整个artifact模型。

### 2.5 “A是唯一合法ID来源”与“此前检索结果也可提供ID”应统一

原稿两处契约不一致。建议统一为：**ID必须来自实际工具输出，不得由模型推测。**

但当前[retrieve_policy的模型上下文](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/services/rag.py:113)没有打印chunk_id；ID存在sources元数据里，模型不能自动读到artifact。如果初版只准备让A提供ID，就将B描述限定为使用A返回的ID；若还要支持直接读取刚检索过的块，search_policy的content中也要显式提供ID。

B应校验回读payload的chunk_id与请求值相同，并按请求顺序返回；不能用标题模糊匹配。查不到只说明当前索引没有该块，不说明这项政策不存在。原稿“可能来自其他会话”也不准确：政策库是共享的，同库相同ID可以来自其他会话。

### 2.6 B的状态与适用提醒应和现有检索口径一致

现有检索过滤status=现行。B若无条件按ID读取，会绕过这个约束。建议初版同样只将现行块作为当前政策依据；遇到其他状态，明确提示并建议查现行版本。这只是保持检索入口一致，不是在工具里代替模型作资格判断。历史版本比较可以留到确有需求时再扩展。

`scope_note`和`verified_at`建议返回，effective_from/effective_to也一并保留，沿用当前rag上下文格式。这些内容比多读一块无关政策更有价值，尤其涉及单位领取、港澳适用范围和申请窗口时。

## 3. A的轮次语义、提示词与兜底

**按HumanMessage分轮，并排除当前这一轮。** A先从runtime.state定位目标轮，再优先读取该HumanMessage的presentation；fallback只能对该轮消息调用historical_runtime，不能把整个历史传进去。否则会把更早城市、其他问题的检索记录混在一起。

旧记录缺presentation时，historical_runtime会把还原记录标成done，见[presentation.py](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/presentation.py:67)。A不能据此断言当时回答完整结束；应报告“终止状态未记录，以下为可恢复的工具记录”。工具未返回时也不一定是“没有检索记录”，可能是“记录了调用开始，尚无完成结果”。

A中的4000字是“已输出的AI回答”上限，不是政策正文上限。这个字符上限可以作为初版保护，不必再引入一套token预算系统。但超限只返回前4000字会丢掉真正的续写位置，应保留末尾待续段并注明省略范围；块ID列表和截断标记须完整。

“第二次继续一定用turns_back=2”不应写成固定规则。上一轮可能已经补查了更好的资料，也可能已换题；模型应依据返回的问题和状态选择回看位置。A返回选中轮的问题、轮ID、可回看轮数，越界时告知实际可用N轮即可。上限5可以保留，一次仍只返回被选中的一轮。

提示词第4条和原有“政策类问题必须优先search_policy”在字面上存在优先级冲突，不能仅说“A、B都取证所以不冲突”；A本身不提供政策证据。建议统一成：

> 用户要求接着上一轮回答时，先回看该轮执行状态。当前可见材料足以支持接下来的内容时可直接续写；需要已知块的当前内容时按ID读取，块不相关、缺失或材料不足时按主题检索。回看执行状态不等于已经获得政策依据。

模型不应固定走完A→B→search：A发现旧结果方向不对，就直接search；仅解释上一轮为什么停止，也无需B。这样才符合模型自主判断的目标。

还需补看[force_answer_node](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/graph.py:124)：它只拼found工具正文，并把最后一条HumanMessage作为问题。如果最后一句是“继续”，A是unknown而被忽略，兜底可能丢掉原业务问题和待续位置。后续实现须将A中的任务状态作为单独的任务说明带给兜底，不能为此把A伪装成found政策证据。原稿代码触点表应补上这一路径。

## 4. 调用预算与前端边界

原稿把“模型看A判断”和“模型发出B调用”分成两次模型调用，容易误解。通常它们是同一次返回：模型阅读A后，输出一句说明并发出B调用。

| 正常路径 | 模型调用 | 工具调用 |
|---|---:|---:|
| A→B→总结 | 3 | 2 |
| A发现方向不对→search→总结 | 3 | 2 |
| A→B→search→总结 | 4 | 3 |

现有8次模型、10次工具的配置通常能覆盖这些路径，初期不用提高。**但它们不是整个HTTP请求的全局封顶。** 本机小探针将单次agent模型上限设为3，外层进入agent两次，总计调用4次且没有触限；外层重试会重新进入agent。force_answer还会额外调用不经过这组限额的裸模型。原稿关于“外层重试再吃几次就必然触顶”的解释应修正。

同步Qdrant回读在异步工具中继续用asyncio.to_thread，复用现有客户端；不新增连接池、缓存或重试体系。

不改前端可以完成基本功能：A、B会有工具卡片，B成功返回SearchArtifact实例及PolicySource后，正常完成的续答能走现有来源链路。不过应限定承诺：

- 新工具当前会显示英文函数名；中文标签可后补。
- A不提供sources是正确的；仅调用A就结束，本轮仍没有政策来源。
- 再次停止时，前后端原有隐藏来源的逻辑依然存在；双工具没有解决“停止轮来源展示”。

## 5. 能否像Umi一样，交替正文与工具后再总结

**能，执行层已经适合，不需要改成手写while循环。**

项目保留的[Umi聊天图](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/docs/learning/originals/umi/src/umi/graph.py.txt:168)同样使用create_agent；Umi的Work模式另外用了Agents SDK，但不需要为了模仿其输出体验迁移过去。当前[service.py](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/service.py:984)也已经分别消费模型正文、工具开始、工具结束事件。[LangChain流式说明](https://docs.langchain.com/oss/python/langchain/streaming)

本机脚本模型验证得到如下原生消息顺序：

```text
AI正文：“我先回看上一轮的执行记录。” + tool_calls[A]
ToolMessage[A]
AI正文：“已经找到记录，我读取对应片段。” + tool_calls[B]
ToolMessage[B]
AI最终正文：“资料读取完成，下面给出总结。”
```

关键是同一条AI消息可以同时包含给用户的简短说明与tool_calls。无需先让模型单独说一段，再人为触发下一轮；若模型只返回正文而没有tool_calls，agent通常就把该次任务视为可以结束。

建议先用提示词引导自然节奏：

> 需要工具时，用一句简短说明交代接下来要查什么；得到结果后，给出必要的核实结果，再决定是否继续调用工具。证据足够时直接总结。不要为了凑流程额外调用工具，也不要在每次工具前重复长篇介绍。

这能引导行为，但不能保证真实模型每次都恰好输出一段文字、一个调用。`parallel_tool_calls=False`只有部分模型/接口支持；LangChain文档也明确限定了这一点。本次查到的DeepSeek Chat Completions参数页没有列出该字段，因此不能承诺加一个参数就能强制当前接口串行。鉴于这不是硬需求，初版保留模型自主调用即可，不开发丢弃多余tool_call之类的拦截器。[LangChain并行调用说明](https://docs.langchain.com/oss/python/langchain/models)、[DeepSeek接口参数](https://api-docs.deepseek.com/api/create-chat-completion/)

**执行顺序与界面排版是两件事。** 当前[MessageItem](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/FRONT/src/components/MessageItem.tsx:167)把运行记录统一放在答案前，正文放在一个text里；[历史整理](E:/SOME_SEVEN_PROJECT-57/RAG_GBA_Policy/BACK/src/gba_policy/chat/service.py:368)也会把多次AI正文合并。于是运行时可以交替执行，最终界面仍是“一张运行记录＋一段合并正文”。

如果只希望用户能看到阶段性说明和最终总结，保留现有界面即可。若要严格显示“文字块→工具卡片→文字块→工具卡片”，并保证刷新后仍按原位置回放，则需要保存有序内容块、调整流式协议和前端渲染，超出了“仅加两个工具”的范围。这个排版升级建议后置。

## 6. 对六个开放问题的直接回答

| 问题 | 建议 |
|---|---|
| A是否排除出recent_tools | 排除，保留unknown、sources=[]；同时承认现有gate不会因此自动验证答案有证据 |
| A的4000字上限 | 初版可用，长回答保留待续末尾并说明截断；不必新增token预算逻辑 |
| turns_back上限3还是5 | 5即可；严格分轮，越界返回实际N轮。不要把第二次继续固定映射到2 |
| B是否返回scope_note、verified_at | 返回，并保留生效/终止日期、当前状态、官方标题与URL |
| A是否带检索时间 | 可以复用已有startedAt；只作时间线，不作为片段版本或政策有效性的证明 |
| 是否做缓存 | 暂不做。按ID回读不调用Embedding，先避免缓存失效与重复状态维护 |

## 7. 建议实施范围与验收

第一阶段只做A、B、工具注册、提示词一致性及必要的证据状态/兜底适配；保留现有切分、融合策略、图结构和数据库。初版接受老会话缺ID时重新检索，不建设历史索引版本库。Umi式简短进度说明可同时写入提示词，精细时间线排版后置。

验收重点应包括：成功检索后停止再继续；工具尚未返回即停止；连续两次继续与切换分支；仅问执行状态；B全部未命中及部分命中；同ID重建后正文变化；老记录无chunk_id；接近调用限额时仍能识别原问题；完整保留单块后半段适用条件；实模型能否自然输出简短说明与最终总结。

本次本地验证只证明框架循环、工具读取未压缩状态、限额作用范围及序列化行为，没有调用真实回答模型，不能将脚本模型的输出节奏当成DeepSeek真实效果。此前148通过等测试成绩也不代表尚未实现的双工具方案已经通过验收。

验证辅助文件保存在`E:\Codex\Workspace\rag-tools-review-20261119`，未加入项目运行路径。
