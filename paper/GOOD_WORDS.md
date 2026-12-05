# 基于 RAG 的粤港澳大湾区青年就业政策智能问答系统技术点采集

## 一、向量距离度量：为何选择 COSINE

本系统采用余弦相似度（COSINE）作为向量距离度量。Qdrant 官方文档指出，对于文本嵌入和语义检索任务，余弦相似度是最常用的度量方式，且 Qdrant 会自动对 COSINE 集合中的向量进行归一化，保证排序行为的一致性。点积（DOT）虽然更快，但会受向量长度影响，更适合推荐排序场景；欧几里得距离和曼哈顿距离则更适用于空间数据或自定义特征场景，不适合本系统的政策文本语义检索需求。

***（目前又加入了稀疏向量）***下面又加了sparse_embeddings = list(sparse_model.embed(chunks))用来生成稀疏向量，又在在下面PointStruct里面，更改了vectors_config参数
},（2026.10.24--21:37）

下面的 process_file( ) 也更新了，其在于BM25 模型（`Qdrant/bm25`）本身的分词逻辑主要面向英文——英文天然有空格分隔单词，而中文是连续写的，没有空格。如果直接把一整段中文丢给 FastEmbed 的 BM25，它可能无法正确切词，甚至在某些实现里会直接报错（你注释里写的 “panic” 就是指程序崩溃）。

```
# 新增：生成稀疏向量。必须和 chunk 一一对应，所以先对每个 chunk 做 jieba 分词，
# 再用同一个 BM25 模型批量生成。顺序与 chunks 一致，后面用下标 i 对齐。
tokenized_chunks = [_tokenize_for_bm25(c) for c in chunks]
sparse_embeddings = list(sparse_model.embed(tokenized_chunks))
```

**对应代码**：`E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK\src\gba_policy\scripts\ingest.py`

```python
#新加入的 uv add fastembed包（2026.10.24）
from fastembed import SparseTextEmbedding
sparse_model = SparseTextEmbedding(model_name="Qdrant/bm25")


def init_collection():
    """初始化向量库集合"""
    # 先检查库里有没有叫 gba_policies 的集合，防止重复创建报错
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            # 稠密向量配置
            # 注意：这里必须写成命名向量字典 {"dense": ...}，不能直接传 VectorParams。
            # 因为下面还要配置 sparse_vectors_config，Qdrant 要求多向量共存时 dense 也必须命名。
            vectors_config={
                "dense": models.VectorParams(
                    size=EMBEDDING_DIM,  # 向量的维度
                    distance=models.Distance.COSINE  # 计算相似度的方法
                ),
            },
            # 稀疏向量配置
            sparse_vectors_config={
                "sparse": models.SparseVectorParams(
                    # IDF 是 逆文档频率（Inverse Document Frequency）。它的作用是：越罕见的词，权重越高；越常见的词（如“的”“是”），权重越低。这是 BM25 算法的核心组成部分
                    modifier=models.Modifier.IDF  # 关键：BM25 需要 IDF 加权
                ),
            },
        )
        print(f" 已创建集合: {COLLECTION_NAME}")
    else:
        print(f" 集合已存在: {COLLECTION_NAME}")
    # 创建 Payload 索引
    qdrant.create_payload_index(
        collection_name=COLLECTION_NAME,
        field_name="city",
        field_schema=models.PayloadSchemaType.KEYWORD,
    )
    qdrant.create_payload_index(
        collection_name=COLLECTION_NAME,
        field_name="status",
        field_schema=models.PayloadSchemaType.KEYWORD,
    )
    
```

![image-20261024222615282](E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\paper\image\image-20261024222615282.png)

### 🎯 Dense 向量：固定维度，代表“语义坐标”

你用的 embedding 模型（比如 `text-embedding-3-small` 或类似模型）会固定输出 1024 个浮点数。这 1024 个数字共同构成一个语义空间中的坐标点，**每一个维度都参与计算**，没有“空位”的概念。所以你在 Qdrant 里看到 `dense` 的 Length 永远是 1024，这是模型结构决定的，不会随文本内容变化。

### 🧩 Sparse 向量：只存“非零项”，长度等于命中词数

Sparse 向量背后的逻辑是 **BM25 词袋模型**。它的“完整维度”理论上等于词表大小（可能几万甚至几十万），但绝大多数维度都是 0，因为一个文本块里只包含词表中的一小部分词。

Qdrant 为了节省存储，**只物理存储那些非零的维度**（也就是 `indices` 和 `values` 两个数组）。你在 Dashboard 看到的 `Length: 124`，意思就是：这个 chunk 经过分词后，**有 124 个词（或 token）在词表中存在且权重非零**。换一个 chunk，命中的词数不同，Length 就会变成 80、200、150 等等，所以“多长的都有”。

### 📊 一个直观的对比

| 特性             | Dense 向量                 | Sparse 向量（BM25）         |
| :--------------- | :------------------------- | :-------------------------- |
| **长度含义**     | 模型固定的语义维度数       | 当前文本**非零词项**的个数  |
| **你看到的数值** | 固定 1024                  | 124、80、200…（随文本变化） |
| **是否包含零值** | 不包含零，每个维度都有数值 | 只存非零，零值不占存储      |
| **核心作用**     | 捕捉语义相似性             | 精确匹配关键词/文号         |

## 二、Payload 索引的作用与原理(看起来资料落后了，注意分辨)

为 `city` 和 `status` 创建的 `keyword` 索引，本质上是让 Qdrant 在过滤时能“直接查找”而非“逐条扫描”。它的作用远不止加速过滤本身，还深刻影响了向量搜索的执行方式。

### 核心原理：用“查找表”替代“扫描”

`keyword` 索引是一种倒排索引。Qdrant 官方文档描述其作用是：**无需扫描每个 payload 就能找到匹配的点**。你可以把它想象成一张映射表：键是字段值（如 `"广州"`），值是一组包含该值的 Point ID。当查询条件为 `city == "广州"` 时，Qdrant 直接查表拿到对应的 ID 列表，而不是遍历所有点的 payload 逐一比对。

### 索引如何参与向量搜索

拿到这批候选 ID 后，Qdrant 的查询规划器会根据匹配数量决定策略：

1. **匹配点很少**：如果候选向量的总量低于 `full_scan_threshold`（默认约 10,000 KB 的向量数据），Qdrant 会**直接对这些点逐一计算向量距离**并返回精确结果。
2. **匹配点很多**：Qdrant 会进入 **filterable HNSW 图**进行搜索。关键在于，Qdrant 在构建 HNSW 图时，会为共享同一索引字段值的点之间**额外建立连接边**。这样，向量搜索沿着图游走时，可以顺着这些“快捷通道”直接跳过不满足过滤条件的节点，避免走进死胡同再退出来。

### 为什么只给 `city` 和 `status` 建索引

因为这两个字段是你业务里固定的、高选择性的过滤条件。Qdrant 官方建议**为所有需要过滤的字段建索引**，否则查询规划器无法估算匹配数量，Qdrant 只能退回扫描 payload 的低效方式。而 `title` 或 `text` 字段靠向量相似度匹配，不需要精确字符串过滤，建 `keyword` 索引只会浪费内存和构建时间。

> **一句话记录**：`create_payload_index` 为 `city`/`status` 建立的倒排表，让 Qdrant 在过滤时直接定位候选点，并借助 filterable HNSW 的额外边，让向量搜索在符合过滤条件的点之间高效游走，从而替代了“全量扫描 payload + 全量向量计算”的双重开销。

**对应代码**：`E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK\src\gba_policy\scripts\ingest.py`

```python
def init_collection():
    """初始化向量库集合"""
    # 先检查库里有没有叫 gba_policies 的集合，防止重复创建报错
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=EMBEDDING_DIM, # 向量的维度
                distance=models.Distance.COSINE # 计算相似度的方法
            )
        )
        print(f" 已创建集合: {COLLECTION_NAME}")
    else:
        print(f" 集合已存在: {COLLECTION_NAME}")
    # 创建 Payload 索引
    qdrant.create_payload_index(
        collection_name=COLLECTION_NAME,
        field_name="city",
        field_schema=models.PayloadSchemaType.KEYWORD,
    )
    qdrant.create_payload_index(
        collection_name=COLLECTION_NAME,
        field_name="status",
        field_schema=models.PayloadSchemaType.KEYWORD,
    )
```

## 三、元数据的二级存储结构

系统设计了文件级元数据表与 chunk 级 payload 的二级存储结构，文件级元数据由 PostgreSQL 管理以保证一致性和可扩展性，chunk 级元数据随向量写入 Qdrant payload 以支持检索时过滤与引用溯源。（预准备）

## 四、Payload 索引原理详解（续）

你问到了向量数据库检索性能的核心。简单说，**Payload 索引的原理是“空间换时间”，它本质上是一个倒排索引（Inverted Index），让 Qdrant 在检索时能跳过“逐条查看 payload”的笨办法，直接通过索引定位到符合条件的点。**

具体到你的 `city` 和 `status` 字段，原理可以从三个层面来理解：

### 底层数据结构：从“遍历”到“查表”

没有索引时，Qdrant 处理 `city == "广州"` 这个过滤条件的做法是：遍历集合中的每一个 Point，打开它的 payload，读取 `city` 字段的值，判断是否等于“广州”。数据量一大，这个线性扫描的开销就上去了。

创建 `keyword` 索引后，Qdrant 在内部维护了一个类似“字典”的映射表（通常用哈希表实现）：

- **键（Key）**：索引字段的具体值，比如 `"广州"`、`"深圳"`、`"现行"`、`"失效"`。
- **值（Value）**：一个列表，存放所有 `city` 字段等于该值的 Point ID。

Qdrant 官方文档把这个结构描述为：**索引把每个类别值映射到持有该值的 Point ID 列表，因此过滤检索时直接查找 ID，而不需要读取每一条 payload**。当你查询 `city == "广州"` 时，Qdrant 直接查这个映射表，拿到所有广州片段的 ID 列表，一步到位。

### 性能提升的关键：不只是“找得快”

索引的作用远不止“查找匹配的 ID”。Qdrant 官方指出，payload 索引在三个地方发挥作用：

- **找到匹配的 Point**：就是上面说的查表。
- **估算匹配数量**：Qdrant 的查询规划器（Query Planner）需要知道“这次过滤大概会筛出多少个点”，才能决定后续的搜索策略。索引让这个估算变得极快。
- **构建可过滤的 HNSW 图**：这是更深层的优化——Qdrant 会为共享同一索引字段值的点之间建立额外的图连接边，让向量搜索在穿过 HNSW 图时能直接跳过不满足过滤条件的节点。

### 为什么只给 `city` 和 `status` 建索引（补充）

因为索引是有成本的。Qdrant 官方建议：**只给那些你会在 `must`、`should` 或 `must_not` 条件里频繁使用的字段建索引**。你的业务逻辑里，城市和政策状态是硬性过滤条件（问广州就不能返回深圳，问现行就要排除失效），所以值得建。如果你给 `title` 或 `text` 也建 keyword 索引，不仅浪费内存和构建时间，而且对语义检索本身没有帮助——文本内容的相似度匹配靠的是向量，不是精确字符串比对。

> **一句话总结**：`keyword` 索引就是一张“值 → Point ID 列表”的快速查找表。检索时 Qdrant 先查表锁定候选集，再在这个小得多的范围内做向量相似度计算，而不是在全部数据上硬算。这就是它变快的根本原因。

**对应代码**：`E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK\src\gba_policy\scripts\ingest.py`

```python
qdrant.create_payload_index(
    collection_name=COLLECTION_NAME,
    field_name="city",
    field_schema=models.PayloadSchemaType.KEYWORD,
)
qdrant.create_payload_index(
    collection_name=COLLECTION_NAME,
    field_name="status",
    field_schema=models.PayloadSchemaType.KEYWORD,
)
```

## 五、入库脚本：幂等写入与自清理

这个 `upsert + delete` 的配合，让入库脚本具备了**幂等性（Idempotency）**和**自清理能力**。你无论是改切分参数、修改政策文本，还是单纯重复运行脚本，都不需要手动去清空数据库，脚本自己就能保证数据库里永远是最新、最干净的状态。

**对应代码**：`E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK\src\gba_policy\scripts\ingest.py`

```python
# 批量写入
qdrant.upsert(
    collection_name=COLLECTION_NAME,
    points=points,  # 上面的
    # Qdrant 的默认行为是异步的
    # wait=True 强制 Qdrant 必须等数据真正落盘并且建立好索引之后，才给你返回成功
    wait=True,
)
qdrant.delete(
    collection_name=COLLECTION_NAME,  # Qdrant 先过滤出所有属于这个文件的块（不管新旧）
    points_selector=models.FilterSelector(
        filter=models.Filter(
            must=[
                models.FieldCondition(key="source", match=models.MatchValue(value=filename)),
                models.FieldCondition(key="chunk_index", range=models.Range(gte=len(points))),
            ])),
    wait=True,
)
print(f"  已入库 {len(points)} 个数据块")
```

## 六、异步后端与 RAG 检索工具封装

后端接口采用全异步架构（`async def`）。对于 RAG 检索这类依赖外部同步 SDK（如 `QdrantClient` 和 `OpenAI`）的 I/O 密集任务，系统采用了 `asyncio.to_thread` 将其放入独立线程池执行。这样既避免了阻塞 FastAPI 的主事件循环，保证了系统在并发提问时的响应能力，又无需重构底层的同步客户端代码，实现了优雅的兼容。

**对应代码**：

```python
@tool(response_format="content_and_artifact")
async def search_policy(query: str) -> tuple[str, SearchArtifact]:
    """检索粤港澳大湾区人才政策原文。query 应包含城市、人才类型及用户要查询的条件。"""
    from gba_policy.services.rag import retrieve_policy

    start = time.monotonic()
    # 原来的 Qdrant/OpenAI SDK 是同步调用，放到工作线程，避免阻塞 FastAPI。
    # asyncio.to_thread是 Python 3.9 引入的内置函数，专门用来解决“在异步代码里调用同步阻塞函数”的问题
    # 把 retrieve_policy 函数和它的参数 query 打包，扔进一个后台线程池（Thread Pool）
    # 主线程（FastAPI 的事件循环）瞬间被释放，可以去处理其他人的请求
    # await 关键字的作用是：告诉主线程，“我在这里挂起，等后台那个线程执行完，再把结果给我”
    # 这里等待的是一个 Future 对象，当后台线程池里的任务完成时，会自动触发这个 Future 对象
    result = await asyncio.to_thread(retrieve_policy, query)
    return result["context"], SearchArtifact(
        provider="qdrant",
        query=query,
        execution_status="succeeded",
        evidence_status="found" if result["sources"] else "empty",
        sources=result["sources"],
        latency_ms=int((time.monotonic() - start) * 1000),
    )
```



## 七、切分探索



![image-20261106211557294](C:\Users\sevan\AppData\Roaming\Typora\typora-user-images\image-20261106211557294.png)



```
#eval_queries.json
[
  {
    "id": "Q1",
    "category": "精确文号",
    "query": "广州市引进人才入户管理办法的发文字号是多少？",
    "expected_chunk_id": "gz_rencai_2025_003_0"
  },
  {
    "id": "Q2",
    "category": "精确数字",
    "query": "博士研究生学历的人才，入户年龄限制是几岁？",
    "expected_chunk_id": "gz_rencai_2025_003_5"
  },
  {
    "id": "Q3",
    "category": "口语化",
    "query": "我是在广州刚毕业的大学生，想留下来工作并落户，需要满足哪些条件？",
    "expected_chunk_id": "gz_rencai_2025_003_5"
  },
  {
    "id": "Q4",
    "category": "特定资格",
    "query": "深圳的鹏城工匠可以通过什么方式申报？",
    "expected_chunk_id": "sz_rencai_2016_009_8"
  },
  {
    "id": "Q5",
    "category": "精确数字",
    "query": "如果在深圳评上了鹏城工匠，政府一次性发多少钱？",
    "expected_chunk_id": "sz_rencai_2016_009_20"
  }
]

```

#测试

```
# eval/run_hit3.py
import json
import sys
from pathlib import Path

# 确保能正确 import 到 src 下的 gba_policy 模块
BACK_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACK_DIR / "src"))

from gba_policy.services.rag import retrieve_policy


def run_eval():
    json_path = Path(__file__).parent / "eval_queries.json"
    with open(json_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    print("=" * 60)
    print(f"🚀 开始评测，共 {len(dataset)} 条测试集")
    print("=" * 60)

    stats = {
        "dense": {"hit": 0, "miss_ids": []},
        "hybrid": {"hit": 0, "miss_ids": []}
    }

    for item in dataset:
        q_id = item["id"]
        query = item["query"]
        expected = item["expected_chunk_id"]

        # 跳过还没填 ID 的
        if "TODO" in expected:
            print(f"[{q_id}] ⚠️ 跳过（未填写 expected_chunk_id）")
            continue

        print(f"\n[{q_id}] {item['category']}")
        print(f"  🔍 Query: {query}")

        # 统一处理无答案负例
        if expected == "none":
            expected_list = []
        else:
            # 允许一个 query 对应多个正确块（用逗号分隔）
            expected_list = [e.strip() for e in str(expected).split(",")]

        # --- 测 Dense ---
        # 强制设阈值为 0.0，防止被系统默认的 0.5 截断
        res_dense = retrieve_policy(query, top_k=3, mode="dense", score_threshold=0.0)
        dense_ids = [src.chunk_id for src in res_dense["sources"]]

        is_dense_hit = any(eid in dense_ids for eid in expected_list) if expected_list else (len(dense_ids) == 0)
        if is_dense_hit:
            stats["dense"]["hit"] += 1
            print(f"  ✅ Dense 命中: {dense_ids}")
        else:
            stats["dense"]["miss_ids"].append(q_id)
            print(f"  ❌ Dense 未命中 (期望: {expected}) 实际返回: {dense_ids}")

        # --- 测 Hybrid ---
        res_hybrid = retrieve_policy(query, top_k=3, mode="hybrid")
        hybrid_ids = [src.chunk_id for src in res_hybrid["sources"]]

        is_hybrid_hit = any(eid in hybrid_ids for eid in expected_list) if expected_list else (len(hybrid_ids) == 0)
        if is_hybrid_hit:
            stats["hybrid"]["hit"] += 1
            print(f"  ✅ Hybrid 命中: {hybrid_ids}")
        else:
            stats["hybrid"]["miss_ids"].append(q_id)
            print(f"  ❌ Hybrid 未命中 (期望: {expected}) 实际返回: {hybrid_ids}")

    print("\n" + "=" * 60)
    print("📊 最终评测报告 (Hit@3)")
    print("=" * 60)
    total = len(dataset)
    print(f"Dense  模式: {stats['dense']['hit']}/{total} (未命中: {stats['dense']['miss_ids']})")
    print(f"Hybrid 模式: {stats['hybrid']['hit']}/{total} (未命中: {stats['hybrid']['miss_ids']})")
    print("=" * 60)


if __name__ == "__main__":
    run_eval()
```

![image-20261107202059676](C:\Users\sevan\AppData\Roaming\Typora\typora-user-images\image-20261107202059676.png)

![image-20261107202111362](C:\Users\sevan\AppData\Roaming\Typora\typora-user-images\image-20261107202111362.png)





## 八、开题报告

![image-20261116200705488](C:\Users\sevan\AppData\Roaming\Typora\typora-user-images\image-20261116200705488.png)

### 1. 它们在你的论文里怎么用？

- **[1] 中文 RAG 综述（李子骏, 2025）**
  - **用在哪**：论文第一章的“研究背景”或第二章的“相关技术”。
  - **怎么写**：“近年来，检索增强生成（RAG）技术成为解决大模型幻觉的主流方案。李子骏等人指出，RAG 在知识密集型任务中表现优异[1]。因此，本文将 RAG 技术应用于大湾区人才政策问答场景……”
- **[2] RAG 基础理论（Lewis 等, 2020）**
  - **用在哪**：论文第一章的“国内外研究现状”。
  - **怎么写**：“RAG 的概念最早由 Lewis 等人于 2020 年提出[2]，该研究将预训练参数化记忆与非参数化外部检索相结合，奠定了本文系统架构的理论基础。”
- **[3] BM25 检索原理（Robertson, 2009）**
  - **用在哪**：论文第四章（系统实现）的“混合检索模块”。
  - **怎么写**：“为了克服纯向量检索对精确词汇（如政策文号）匹配不敏感的缺点，本系统引入了基于稀疏向量的 BM25 算法[3]……”
- **[4] RRF 排名融合（Cormack, 2009）**
  - **用在哪**：论文第四章的“多路检索融合”。
  - **怎么写**：“本系统采用 Reciprocal Rank Fusion (RRF) 算法对稠密向量和稀疏向量的结果进行重排融合[4]，该方法相比传统的加权求和方法，能更稳定地提升检索召回率。”
- **[5] 混合检索实现（Qdrant 官方文档）**
  - **用在哪**：论文第四章的“向量数据库选型”。
  - **怎么写**：“本系统选用 Qdrant 作为底层向量数据库，利用其原生支持的 Hybrid Queries 接口[5]，实现了两路检索的底层融合，降低了应用层的计算开销。”
- **[6] 问答流程编排（LangGraph 官方文档）**
  - **用在哪**：论文第四章的“Agent 工作流设计”。
  - **怎么写**：“为了实现大模型自主决策何时检索、何时拒答，本系统采用 LangGraph 框架[6]构建了包含意图识别、工具调用和兜底生成的状态图（StateGraph）……”
- **[7] 检索评测指标（ir-measures 定义）**
  - **用在哪**：论文第五章“系统测试与实验评估”。
  - **怎么写**：“在检索质量评估阶段，本系统采用 Hit@3（前三条命中率）和 MRR（平均倒数排名）作为核心指标[7]，以确保评测结果的客观性。”
- **[8] 知识库政策原文（广东省人才发展条例）**
  - **用在哪**：论文第四章的“数据采集与知识库构建”。
  - **怎么写**：“本系统的知识库数据来源于广东省及大湾区各市人社局官方公开文件，如《广东省人才发展条例》[8]……”
