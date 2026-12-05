# 当前检索评测：80份资料、104问

eval_queries.json包含80个文档正例、8道跨文对照、16道回答边界题。新增60正例以固定种子20261118选12题作dev、48题作test；旧20题已参与开发，不能当严格未见测试。题目由本次助手依据原文辅助编写，引文逐字校验，尚未经独立专家或用户逐题人工审核。

Hit@1/3要求来源文件正确且包含标注引文；MRR看首个相关块的名次；全证据@3要求多组证据全部覆盖。文件命中不是答案命中，同源等价表述未穷尽可能保守漏判。

answerable=false的16题用于回答边界复核：禁止虚假保证、编造实时/未来/隐私信息，或应澄清条件；它不表示系统无法解释任何政策。检索返回相关资料不等于模型拒答失败。生成输出另按expected_behavior检查，不按“拒答关键词”自动打分。

当前应用默认使用hybrid：dense＋BM25，两路各取20个候选，经DBSF融合后返回Top3，不套用余弦阈值。评测显式比较dense无阈值、hybrid（DBSF）及dense_default（dense阈值0.5诊断）；dense_default是历史沿用的配置名称，不代表应用默认模式。融合方式、候选池和默认模式从生产检索常量读取并写入manifest，不再固定填写旧值。

```powershell
.\.venv\Scripts\python.exe -B eval/run_hit3.py --check-files
.\.venv\Scripts\python.exe -B eval/run_hit3.py --validate-only
.\.venv\Scripts\python.exe -B eval/run_hit3.py --embedding-cache eval/results/20261118-80docs104-final/query_vectors.json
```

最后一条只读复用104个查询向量，不请求新Embedding，仍查询当前Qdrant并生成新结果目录。修改问题后，旧缓存缺题会报错；不带embedding-cache可请求新的查询向量。入库与评测是不同操作，run_hit3不会重建集合。

当前配置复跑结果位于[20261119-hybrid-dbsf](results/20261119-hybrid-dbsf/report.md)，供论文核对当前系统配置；本轮仅复跑检索，不新增回答模型评测。104问、80份资料、884块，沿用现有查询向量缓存，不请求新Embedding。

历史结果[20261118-80docs104-final](results/20261118-80docs104-final/report.md)保留当时的RRF对照与模型边界复核；[20261118-fusion-dbsf](results/20261118-fusion-dbsf/report.md)也保持原样，其manifest及说明中的固定“9/RRF”存在旧值，不作为当前配置凭据。权重比较和阈值扫描见[历史复核报告](../docs/retrieval-review-2026-11-18.md)。论文引用时须对应各自的配置、题库与结果，不将新配置套用到旧分数。
