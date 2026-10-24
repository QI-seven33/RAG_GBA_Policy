# 基于 RAG 的粤港澳大湾区人才政策智能问答平台技术点采集

## 一、向量距离度量：为何选择 COSINE

本系统采用余弦相似度（COSINE）作为向量距离度量。Qdrant 官方文档指出，对于文本嵌入和语义检索任务，余弦相似度是最常用的度量方式，且 Qdrant 会自动对 COSINE 集合中的向量进行归一化，保证排序行为的一致性。点积（DOT）虽然更快，但会受向量长度影响，更适合推荐排序场景；欧几里得距离和曼哈顿距离则更适用于空间数据或自定义特征场景，不适合本系统的政策文本语义检索需求。

**对应代码**：`E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\BACK\src\gba_policy\scripts\ingest.py`

```python
def init_collection():
    """初始化向量库集合"""
    # 先检查库里有没有叫 gba_policies 的集合，防止重复创建报错
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=EMBEDDING_DIM,  # 向量的维度
                distance=models.Distance.COSINE  # 计算相似度的方法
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

## 二、Payload 索引的作用与原理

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
