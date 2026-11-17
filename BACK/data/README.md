# 当前政策资料：20份试点

核验日期：2026-11-17（Asia/Shanghai）。活动文件仅为raw/001.txt至020.txt及metadata.json。入库脚本只扫描raw第一层TXT，旧资料已移出该目录。

- 逐份官方来源、有效性和适用限制：[collection_review.md](collection_review.md)。
- 本次抽取记录：[local_audit.json](local_audit.json)。corpus_manifest.json仅为文件记录，不是版本门禁。
- 手动改切分的建议：[切分说明](../docs/chunking-plan-2026-11-17.md)。
- 旧代码排查：[清理审查](../docs/cleanup-audit-2026-11-17.md)。

原100份资料完整备份在`E:\Codex\Workspace\policy-pilot-20docs-20261117\before\BACK\data`，包括metadata、原采集清单及历史审查文件。旧132问题库备份在`E:\Codex\Workspace\policy-pilot-20docs-20261117\before\BACK\eval\eval_queries.json`。旧文档中的100份、1298向量、73.96%等是历史状态，不能当作当前20份资料的成绩。

Qdrant旧1298个测试点已完整导出并验证，随后按明确点ID清空，集合配置保留，当前为0点；完成记录见`E:\Codex\Workspace\policy-pilot-20docs-20261117\index_retirement.json`。备份含稠密向量、稀疏向量、元数据及集合配置。当前未用旧切分器对20份资料重新入库，切分完成后由你手动执行原入库命令。在重新入库前本地政策检索将为空，不会继续召回旧政策。旧对话与附件未清理。

在BACK目录中：

```powershell
.\.venv\Scripts\python.exe -B eval\run_hit3.py --check-files
# 手动修改并检查切分后，再自行运行原入库入口
.\.venv\Scripts\python.exe -m gba_policy.scripts.ingest
```

入库入口会删除并重建现有集合。此次只准备资料和检查现状，没有调用Embedding或执行该入口。新的24问仅是开发冒烟样例，不是正式效果评测。旧查询Embedding缓存保留，但不能与新问题混用。
