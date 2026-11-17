# 已停用的v1评测与原学习注释，保留供逐行对照。
# 原因：固定单一chunk_id、城市含糊、TODO分母及负例混算，不适合100文件新版库。
# 本文件所有旧代码统一注释，不会执行检索；新实现见上级run_hit3.py。
# # eval/run_hit3.py
# import json
# import sys
# from pathlib import Path
# 
# # 确保能正确 import 到 src 下的 gba_policy 模块
# BACK_DIR = Path(__file__).resolve().parent.parent
# sys.path.insert(0, str(BACK_DIR / "src"))
# 
# from gba_policy.services.rag import retrieve_policy
# 
# 
# def run_eval():
#     json_path = Path(__file__).parent / "eval_queries.json"
#     with open(json_path, "r", encoding="utf-8") as f:
#         dataset = json.load(f)
# 
#     print("=" * 60)
#     print(f"🚀 开始评测，共 {len(dataset)} 条测试集")
#     print("=" * 60)
# 
#     stats = {
#         "dense": {"hit": 0, "miss_ids": []},
#         "hybrid": {"hit": 0, "miss_ids": []}
#     }
# 
#     for item in dataset:
#         q_id = item["id"]
#         query = item["query"]
#         expected = item["expected_chunk_id"]
# 
#         # 跳过还没填 ID 的
#         if "TODO" in expected:
#             print(f"[{q_id}] ⚠️ 跳过（未填写 expected_chunk_id）")
#             continue
# 
#         print(f"\n[{q_id}] {item['category']}")
#         print(f"  🔍 Query: {query}")
# 
#         # 统一处理无答案负例
#         if expected == "none":
#             expected_list = []
#         else:
#             # 允许一个 query 对应多个正确块（用逗号分隔）
#             expected_list = [e.strip() for e in str(expected).split(",")]
# 
#         # --- 测 Dense ---
#         # 强制设阈值为 0.0，防止被系统默认的 0.5 截断
#         res_dense = retrieve_policy(query, top_k=3, mode="dense", score_threshold=0.0)
#         dense_ids = [src.chunk_id for src in res_dense["sources"]]
# 
#         is_dense_hit = any(eid in dense_ids for eid in expected_list) if expected_list else (len(dense_ids) == 0)
#         if is_dense_hit:
#             stats["dense"]["hit"] += 1
#             print(f"  ✅ Dense 命中: {dense_ids}")
#         else:
#             stats["dense"]["miss_ids"].append(q_id)
#             print(f"  ❌ Dense 未命中 (期望: {expected}) 实际返回: {dense_ids}")
# 
#         # --- 测 Hybrid ---
#         res_hybrid = retrieve_policy(query, top_k=3, mode="hybrid")
#         hybrid_ids = [src.chunk_id for src in res_hybrid["sources"]]
# 
#         is_hybrid_hit = any(eid in hybrid_ids for eid in expected_list) if expected_list else (len(hybrid_ids) == 0)
#         if is_hybrid_hit:
#             stats["hybrid"]["hit"] += 1
#             print(f"  ✅ Hybrid 命中: {hybrid_ids}")
#         else:
#             stats["hybrid"]["miss_ids"].append(q_id)
#             print(f"  ❌ Hybrid 未命中 (期望: {expected}) 实际返回: {hybrid_ids}")
# 
#     print("\n" + "=" * 60)
#     print("📊 最终评测报告 (Hit@3)")
#     print("=" * 60)
#     total = len(dataset)
#     print(f"Dense  模式: {stats['dense']['hit']}/{total} (未命中: {stats['dense']['miss_ids']})")
#     print(f"Hybrid 模式: {stats['hybrid']['hit']}/{total} (未命中: {stats['hybrid']['miss_ids']})")
#     print("=" * 60)
# 
# 
# if __name__ == "__main__":
#     run_eval()
