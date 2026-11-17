# 当前评测入口：20份试点的开发冒烟检查

2026-11-17：默认eval_queries.json已替换为20个正例、4个边界题，共24问。每份资料一个正例，引文逐字绑定当前20份原文。该小题库只用于切分开发和错误定位，不是正式评测，不能将其成绩当作系统回答准确率。没有执行新检索评分。

原132问题库完整备份于E:\Codex\Workspace\policy-pilot-20docs-20261117/before/BACK/eval/eval_queries.json。results/中的既有结果及Embedding缓存保持原样；旧缓存与新问题不匹配，不能直接复用。资料切分并重新入库后再运行检索评测。现有评分器源码及注释未修改。

只核对本地资料，既不连接数据库也不调用模型：

```powershell
.\.venv\Scripts\python.exe -B eval\run_hit3.py --check-files
```

以下是旧100份/132问阶段的方法记录，样本数及历史成绩不适用于当前20份试点：

---

# 青年就业政策检索评测（2026-11-17修复）

资料采集标签为`gba_youth_employment_20261116_v1`，仅作记录，不是运行限制。用户已手动完成100份文件、1298个片段入库；2026-11-17首轮因Filter日志序列化报错而未完成，不能将该次运行作为有效评分。旧人才政策结果仍在原`results/`目录，旧题库和说明移作`legacy/eval_queries.talent-20261115.v2.json`、`legacy/README.talent-20261115.md`档案，不能作为新课题结果使用。

## 题目与证据

`eval_queries.json`共132问：60个事实意图各有规范问法和情景问法，共120正例，另有12道库外、实时状态、隐私、未来未公布或条件不足问题。覆盖60份资料；100份原文均绑定SHA-256。它们是依据官方原文编写的模拟咨询，**不是真实用户日志，也未经独立领域专家复核**。

涵盖求职材料、毕业去向登记、就业见习、灵活就业、社保补贴、技能培训、基层服务及港澳青年就业。每问保存原文证据、参考答案和可访问的官方来源。问年龄、金额或期限时不能用一段泛泛说明当作命中；并列条件分别标证据组，不能只找到文件标题就算答全。

固定随机种子20261116，按事实意图划分：dev12意图24正例、test48意图96正例；同意图的两种问法不跨集合。负例dev2题、test10题。题库在真实检索前冻结，不根据成绩删难题、换引文或放宽判定。若未来以test结果修改切分，应披露测试集已用于迭代，并另留独立测试样本。

## 测量范围

运行实际`gba_policy.services.rag.retrieve_policy`，单轮取前三个片段；不调用回答模型、Agent或联网搜索，不启动入库。三种模式共享同题真实查询Embedding：dense无阈值排名基线（阈值-1）、hybrid生产RRF流程（两路各预取9条）、dense_default生产0.5阈值诊断。RRF分数与余弦分数不能直接比较。

相关性要求“来源文件符合标注，且片段包含证据原文”。只规范化Unicode全半角和空白，不模糊删除数字或否定词，不依赖旧chunk_id。合法但未标注的替代来源可能造成保守漏判，需人工复核。

| 指标 | 口径 |
|---|---|
| Hit@1 / Hit@3 | 前1/3片段至少覆盖一个必需证据组，属于Success@k口径 |
| MRR@3 | 首个相关片段的排名倒数，前三未命中为0 |
| EvidenceCoverage@3 | 每题召回证据组比例的平均，不等同于标准分块Recall@3 |
| AllEvidence@3 | 所有必需证据组均被前三覆盖 |
| DocumentHit@3 | 文件命中诊断，不能当作答案证据命中 |
| 负例非空召回率 | 是否仍返回片段，不代表生成幻觉率或拒答准确率 |

调用失败保留在分母并单列错误；按事实意图进行2000次分组bootstrap，区间仅描述这批模拟样本。不能把120种问法称为120个独立事实，也不能把检索成绩称为最终回答准确率。

## 执行方法

在`BACK`目录使用现有解释器：

```powershell
# 只核对本地原文、metadata、评测哈希和题库引文，无模型/数据库连接
.\.venv\Scripts\python.exe eval\run_hit3.py --check-files

# 后续修改政策时由你复核后手动入库；该命令会重建已有向量集合
.\.venv\Scripts\python.exe -m gba_policy.scripts.ingest

# 入库后：只读核对真实索引和证据，不生成查询Embedding
.\.venv\Scripts\python.exe eval\run_hit3.py --validate-only

# 入库后：真实检索评测，会调用查询Embedding API并生成独立结果目录
.\.venv\Scripts\python.exe eval\run_hit3.py
```

脚本按自身位置定位BACK，已有结果目录不覆盖。索引文档与metadata不符或原文与题库哈希不一致时拒绝评分。评测保留这些检查是为了防止用旧标注给新资料评分，不限制日常修改政策和入库。修改原文或题库后，应先人工复核，再更新题库内的原文哈希；无需为运行维护`corpus_manifest.json`或固定corpus_id。

结果保留manifest、冻结题库、索引payload快照、证据审查、实际查询向量、逐题原文/分数/错误、汇总和报告。没有保存API Key或`.env`。向量模型名称取当前配置，不能证明旧入库时的精确模型版本；快照不含向量。时延不含缓存Embedding，不能当问答端到端时延。

当前纯内存文本审查见`../data/local_audit.json`，结构边界见`../data/exceptions.md`；这两项不是检索成绩。尤其Y032的四种资格可能超过单轮Top3证据预算，保留问题暴露限制，不据此修改切分或删题。

## 复用这次已经准备好的132个查询向量

PyCharm的脚本参数可填写：

```text
--embedding-cache E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK\eval\results\20261117-144316\query_vectors.json
```

命令行在BACK目录执行：

```powershell
.\.venv\Scripts\python.exe eval\run_hit3.py --embedding-cache eval\results\20261117-144316\query_vectors.json
```

该参数只读复用指定缓存，核对服务地址、模型、维度和题目覆盖；不匹配或缺向量会报错，不自动补调API。仍对本地Qdrant执行真实检索，结果写入新的时间目录，原失败记录和缓存不覆盖。查询参数里的Filter用结构化字典记录，实际传给Qdrant的SDK对象不变。未提供该参数时沿用原行为，调用Embedding准备查询向量。
