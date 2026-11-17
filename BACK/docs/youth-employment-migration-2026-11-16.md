# 青年就业版本改动导读（2026-11-16）

课题改为《基于 RAG 的粤港澳大湾区青年就业政策智能问答系统的设计与实现》。Explore品牌及原技术结构保留，毕业材料未修改。

| 阅读顺序 | 文件 | 改了什么、为什么 |
|---|---|---|
| 1 | `src/gba_policy/policy_scope.py` | 集中业务范围、年龄/毕业年限/城市区县/申请人约束，避免几个入口的口径不一致；不是给所有青年硬设同一个年龄 |
| 2 | `chat/llm.py`、`chat/tools.py` | 更新Agent系统提示和search_policy工具说明；联网搜索关闭时不要求调用不存在的搜索工具；附件仍作参考数据 |
| 3 | `services/rag.py` | 检索必须匹配新版corpus_id及现行状态；先检查索引，再请求Embedding；每段上下文带期限、资料类型和适用提醒；单轮基准用system角色传业务约束 |
| 4 | `corpus.py`、`scripts/ingest.py` | 入库前校验原文、元数据、哈希，失败时不删旧集合；payload补资料版本、主题、对象、期限及备注。原chunk_text函数保持不变，main仍是整库重建 |
| 5 | `chat/graph.py`、`chat/compact_middleware.py` | 兜底只汇总当前用户轮的工具材料；摘要保留决定就业补贴资格的条件。不能因检索来源非空就声称个人符合资格 |
| 6 | `data/raw/`、`metadata.json` | 100份统一UTF-8 TXT，附官方链接。36份原文、27份解读、21份办理说明/指南、16份问答；不能在论文中称为100部独立法规 |
| 7 | `FRONT/src/content.ts`及首页组件 | 首页叙事、城市入口和示例更新为青年就业；聊天空态和页面描述同步更新；官方原名及深圳人才公园等地名保持原样 |
| 8 | `FRONT/scripts/subset-serif.py`、字体子集 | 补齐新文案用字，防止新标题部分字符回退为系统字体；使用既有系统字体与原脚本，不新增依赖 |
| 9 | `eval/eval_queries.json`、`eval/run_hit3.py` | 新增132问，60个事实意图、120正例、12边界题；绑定原文哈希。增加本地check-files校验，旧题库/说明保留为legacy档案，旧结果不沿用 |
| 10 | `tests/` | 更新领域查询，纠正原测试对“已有城市硬过滤”的错误假设；真实检索显式开启。新增Windows测试循环工厂配置，附件集成测试使用临时schema |

默认工作区继续使用`default_chat`。按授权清理了9条旧测试对话、6条版本及其检查点、中间写入和blob；没有保留旧对话兼容分支。测试完成后临时会话、附件与schema由测试自身清理。

原代码注释逐项核对未发现缺失；学习档案校验通过，40份原始学习文件及780条Python注释的SHA-256一致。旧代码中的城市过滤设想保留注释并补实际情况说明，未将其当成已实现能力。

验证：后端42项通过，3项真实检索测试跳过；前端TypeScript及Vite构建通过。构建仍有原有的大于500kB分包提示，本次不做无关拆包调整。政策/题库哈希绑定文件固定LF，避免Git换行转换造成校验不一致。

## 你接下来操作

1. 先看[data/collection_review.md](../data/collection_review.md)和[data/exceptions.md](../data/exceptions.md)。完整省补贴清单暂未纳入，当前多章前缀和多条件Top3覆盖问题单独记录，未擅改切分。
2. 本次**没有运行切分入库、没有调用Embedding生成新向量、没有生成新版检索分数**。确认资料后，在BACK手动运行原入库入口；它会重建向量集合。
3. 入库后先执行`python eval/run_hit3.py --validate-only`，再执行真实评测。数据及方法边界见[eval/README.md](../eval/README.md)。不要将本次单测通过写成系统问答准确率。

原项目改动前文件的本次备份位于`E:\Codex\Workspace\youth-employment-20261116\before`。未提交或推送Git。
