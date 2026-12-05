# rag.py
import jieba
from uuid import NAMESPACE_URL, uuid5
from qdrant_client import QdrantClient
from qdrant_client.http import models
from fastembed import SparseTextEmbedding
from gba_policy.chat.tool_results import PolicySource
from openai import OpenAI
from gba_policy.policy_scope import POLICY_RULES
from gba_policy.text_normalize import normalize_for_query
from gba_policy.config import (
    QDRANT_URL, COLLECTION_NAME,
    EMBEDDING_BASE_URL, EMBEDDING_API_KEY, EMBEDDING_MODEL,
    DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY, DEEPSEEK_MODEL
)

# 连接向量数据库，用来捞数据
qdrant = QdrantClient(url=QDRANT_URL)
# 连接 Embedding 模型，用来把用户的“提问”变成向量
embed_client = OpenAI(base_url=EMBEDDING_BASE_URL, api_key=EMBEDDING_API_KEY or "not-configured")
llm_client = OpenAI(base_url=DEEPSEEK_BASE_URL, api_key=DEEPSEEK_API_KEY or "not-configured")
# 稀疏向量模型，必须与 ingest 侧使用同一个模型名
sparse_model = SparseTextEmbedding(model_name="Qdrant/bm25")

# 余弦相似度的及格线，低于 0.5 的片段会被 Qdrant 直接丢掉
# 注意：这个阈值只在 mode="dense" 时生效。hybrid 模式的融合分数与余弦相似度不是一个量纲，不能混用。
DEFAULT_SCORE_THRESHOLD = 0.5

# 融合前的单路候选池大小：稠密路与稀疏路各取这么多，再融合取 top_k。
# 依据：884 点、88 道正例上，9 -> 20 时 DBSF 的 Hit@1 0.8125 不变、MRR@3 由 0.8750 升到 0.8828；
# 等权 RRF 在同一条件下几乎不动（0.7500/0.8490 -> 0.7500/0.8490）。明细见 eval/results/fusion_ab_*.json。
CANDIDATE_POOL = 20
HYBRID_FUSION = models.Fusion.DBSF
DEFAULT_RETRIEVAL_MODE = "hybrid"


def _tokenize_for_bm25(text: str) -> str:
    """与 ingest 侧保持一致的中文分词。"""
    return " ".join(jieba.cut(text))


def read_chunks_by_id(chunk_ids: list[str]) -> dict[str, dict]:
    """按 chunk_id 回读当前索引里的原文块，不走向量检索。

    入库时 point id = uuid5(NAMESPACE_URL, f"{document_id}_{序号}")（见 scripts/ingest.py），
    所以记得 chunk_id 就能精确定位到同一块：不用重新 embedding，也不会因为检索参数变化
    换成另一批片段。返回 {请求的 chunk_id: payload}，只包含确实读到的那些。

    契约：读到的是**当前索引**中该 ID 对应的内容，不承诺是当时检索到的历史快照。
    如果之后重切分或改过归一化规则，同一 ID 的正文可能已经不同，调用方需要自行提示。
    """

    # 空列表直接返回，不发网络请求，防御无效调用
    if not chunk_ids:
        return {}
    # 调用 Qdrant 的 `retrieve` 接口：**纯主键读取**，不做任何语义搜索、排序、过滤，开销极低
    points = qdrant.retrieve(
        collection_name=COLLECTION_NAME,
        ids=[str(uuid5(NAMESPACE_URL, cid)) for cid in chunk_ids],
        with_payload=True,  # `with_payload=True`：连同块的全部载荷（原文、标题、城市、章节、文号等元数据）一起返回
    )
    found = {}
    # 不相信 “我算出来的 uuid 一定对应这个 chunk_id”，而是以向量库返回的 payload 里自报的 chunk_id 为准
    for point in points:
        payload = point.payload or {}
        chunk_id = payload.get("chunk_id")
        # 只认回读结果自己声明的 chunk_id，避免 ID 冲突时张冠李戴
        if chunk_id in chunk_ids:
            found[chunk_id] = payload
    return found


def retrieve_policy(
    query: str,
    top_k: int = 3,
    score_threshold: float | None = None,
    mode: str = DEFAULT_RETRIEVAL_MODE,
) -> dict:
    """核心检索函数，返回上下文文本与结构化政策来源列表。

    mode:
        "dense"  -> 纯向量检索，可使用 score_threshold
        "hybrid" -> dense + sparse 双路召回后做 DBSF 融合，不使用 score_threshold
    """
    if not EMBEDDING_API_KEY:
        raise RuntimeError("请先在 BACK/.env 中配置 EMBEDDING_API_KEY")

    # 启发式城市识别，后续可替换为 LLM 提取或 query 预处理
    # 注意：这段必须在执行 query_points 之前完成，否则 query_filter 永远是 None，城市过滤不生效。
    # 学习说明（2026-11-16）：上两行是原有设想，目前并未实现城市硬过滤。
    # 以下是旧版本过滤设计的原注释，保留供学习；2026-11-17已简化为仅过滤现行状态。
    # 本次仅过滤资料版本及核验状态；省级与区县适用性仍须结合原文判断。
    query_filter = models.Filter(must=[
        models.FieldCondition(key="status", match=models.MatchValue(value="现行")),
    ])
    # 下行保留原设计说明；现在由用户掌控集合重建，不再执行固定版本校验及额外计数。
    # 入库由用户手动执行；旧集合不能在新课题下悄悄充当有效依据。

    retrieval_query = normalize_for_query(query)
    response = embed_client.embeddings.create(model=EMBEDDING_MODEL, input=retrieval_query)
    dense_vec = response.data[0].embedding

    if mode == "dense":
        threshold = score_threshold if score_threshold is not None else DEFAULT_SCORE_THRESHOLD
        search_result = qdrant.query_points(
            collection_name=COLLECTION_NAME,
            query=dense_vec,  # 刚才调用 Embedding API 返回的列表，因为只问了一句话，所以列表里只有一个元素。取 [0].embedding 就是拿到了那 1024 维的浮点数数组
            using="dense",
            query_filter=query_filter,  # 上面的过滤器，命中了返回城市，没命中返回None
            limit=top_k,
            score_threshold=threshold,
        ).points  # Qdrant 的 query_points 返回的其实是一个 QueryResponse 对象，里面包含了耗时、状态等很多信息。真正的检索结果数据在它的 points 属性里
    else:
        # 新增：生成查询侧的稀疏向量。分词方式必须和 ingest 侧一致，否则词表对不上。
        sparse_vec = list(sparse_model.embed([_tokenize_for_bm25(retrieval_query)]))[0]
        search_result = qdrant.query_points(
            collection_name=COLLECTION_NAME,
            prefetch=[
                models.Prefetch(
                    query=dense_vec,
                    using="dense",
                    limit=CANDIDATE_POOL,  # 多取一些候选给融合用
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=sparse_vec.indices.tolist(),
                        values=sparse_vec.values.tolist(),
                    ),
                    using="sparse",
                    limit=CANDIDATE_POOL,
                ),
            ],
            query=models.FusionQuery(fusion=HYBRID_FUSION),
            limit=top_k,
            query_filter=query_filter,  # 上面的过滤器，命中了返回城市，没命中返回None
            # 注意：hybrid 分支刻意不传 score_threshold。
            # 融合分数与余弦相似度不是一个量纲，和 0.5 不可比，传了会把结果全截断成空。
        ).points

    if not search_result:
        return {"context": "未检索到相关政策依据。", "sources": []}

    context_texts = []
    sources = []  # 必须是 list，不能用 set

    for hit in search_result:
        payload = hit.payload or {}
        text = payload.get("text")
        if not text:
            continue

        title = payload.get("title", "未知政策")
        section = payload.get("section_title", "未知条款")
        doc_id = payload.get("document_id", "")
        # 块ID 打印在上下文里，模型才能在需要复核某一条时用 read_policy_chunk 精确回读；
        # 没有它，模型只能凭标题猜，而标题会重复。
        context_texts.append(
            f"【来源：《{title}》 | 块ID：{payload.get('chunk_id')} | 发文字号：{payload.get('policy_no')} | 适用城市：{payload.get('city')} | 章节：{section}"
            f" | 资料类型：{payload.get('document_type')} | 已核对的政策期限：{payload.get('effective_from') or '原文未明确'}至{payload.get('effective_to') or '原文未明确'}"
            f" | 核验日期：{payload.get('verified_at')} | 适用提醒：{payload.get('scope_note', '')}】\n{text}"
        )

        sources.append(PolicySource(
            chunk_id=payload.get("chunk_id", str(hit.id)), # chunk_id：这是可读 ID（如 gz_rencai_2025_009_0）。前端拿到它，就可以用它做唯一标识去渲染 DOM 节点。如果极端情况下 payload 里没有，就退而求其次用 Qdrant 的底层 UUID（str(hit.id)）。
            document_id=doc_id, # 这是整个文件级别的 ID
            title=title,
            section_title=section,
            source_url=payload.get("source_url", ""), # 源文档的 URL，用于点击跳转
            policy_no=payload.get("policy_no"),
            city=payload.get("city"),
            status=payload.get("status"),
            effective_from=payload.get("effective_from"),
            effective_to=payload.get("effective_to"),
            verified_at=payload.get("verified_at"),
            scope_note=payload.get("scope_note"),
            document_type=payload.get("document_type"),
            url=payload.get("source_url", "") # 源文档的 URL，用于点击跳转  为什么有两遍？ 因为 PolicySource 继承自 SearchSource，而 SearchSource 里有一个必须的 url 字段。为了兼容父类的校验规则，只能把同一个链接赋给这两个字段。前端拿 url 或 source_url 都可以变成 <a> 标签
        ))

    context_str = "\n\n".join(context_texts)

    # 直接返回列表，不要 sorted()，Pydantic 对象无法直接排序
    return {"context": context_str, "sources": sources}



# “它不是死代码，而是作为系统的单轮问答基准（Baseline）保留的
# 在 Agent 聊天模式中，大模型可以自主决定是否检索、检索几次（多轮检索）
# 而 ask_policy_question 强制‘只检索一次、只生成一次’，
# 它用于在后期实验阶段，与 Agent 模式的回答准确性、Token 消耗量、响应延迟进行对比测试。”
def ask_policy_question(query: str, top_k: int = 3) -> dict:
    """独立问答入口；Agent 聊天链路使用 retrieve_policy，避免重复调用 LLM。"""
    result = retrieve_policy(query, top_k)
    context_str = result["context"]
    sources = result["sources"]

    if not sources:
        return {"answer": "根据当前资料，未找到相关政策依据", "sources": []}

    prompt = f"""请严格根据以下【政策背景材料】回答用户问题；这是单轮基准，不会再调用工具。
如果材料中没有相关信息，请直接回答“根据当前资料，未找到相关政策依据”。

【政策背景材料】
{context_str}

【用户问题】
{query}
"""
    llm_response = llm_client.chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": POLICY_RULES + "\n当前为单轮基准，只使用随问题附带的已检索材料，不调用工具。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.1
    )

    return {
        "answer": llm_response.choices[0].message.content,
        "sources": sources
    }


def close_rag_clients():
    qdrant.close()
    embed_client.close()
    llm_client.close()
