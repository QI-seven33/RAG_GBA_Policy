# ingest.py 用于初始化向量库集合，创建向量索引，以及将文本内容转换为向量并存储到向量库中
import os
import re
import json
from uuid import uuid5, NAMESPACE_URL
import jieba
from qdrant_client.http import models
from qdrant_client import QdrantClient
from gba_policy.config import BACK_DIR
from fastembed import SparseTextEmbedding
from openai import OpenAI
from gba_policy.text_normalize import normalize_for_index
from gba_policy.config import (
    QDRANT_URL, COLLECTION_NAME,
    EMBEDDING_BASE_URL, EMBEDDING_API_KEY, EMBEDDING_MODEL, EMBEDDING_DIM
)

# 初始化客户端
qdrant = QdrantClient(url=QDRANT_URL)
# Embedding 使用 OpenAI 兼容格式
embed_client = OpenAI(base_url=EMBEDDING_BASE_URL, api_key=EMBEDDING_API_KEY or "not-configured")
sparse_model = SparseTextEmbedding(model_name="Qdrant/bm25")


def _tokenize_for_bm25(text: str) -> str:
    """中文先 jieba 分词，再用空格连接，避免 fastembed BM25 对中文直接 panic。"""
    return " ".join(jieba.cut(text))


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


# chunk_size=1200：每个文本块的最大字符数
# overlap=150：相邻两块重叠的字符数。如果一句话刚好在 1200 字的地方被切断，前半句在块 A，后半句在块 B，语义就断了。保留 150 字的重叠，能保证上下文连贯
def chunk_text(text, chunk_size=1200, overlap=150):
    """
    分层回退切分：
    1. 优先按“第X条”切
    2. 其次按“一、（一）”编号切
    3. 都没有则回退到段落合并（调大 chunk_size 减少碎片）
    每个 chunk 开头拼接结构路径，保证上下文不丢失。
    """
    if not 0 <= overlap < chunk_size:
        raise ValueError("要求 0 <= overlap < chunk_size")

    # 【新增】尝试抓取整个文档的“第X章”作为全局前缀，保留章节大语境
    chapter_match = re.search(r'(第[一二三四五六七八九十百]+章\s*[^\n]+)', text)
    global_chapter_prefix = f"【{chapter_match.group(1)}】\n" if chapter_match else ""

    # ---------- 尝试 1：按“第X条”切 ----------
    # \n* 匹配前面的换行符和可能的空格，保证只切真正的条款开头
    article_pattern = r'(?=\n第[一二三四五六七八九十百]+条)|(?=^第[一二三四五六七八九十百]+条)'
    if re.search(article_pattern, text):
        segments = re.split(article_pattern, text)
        chunks = []
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            # 单条超长时，在条内按段落再切，但保留条号前缀
            if len(seg) <= chunk_size:
                # 【修改】在这里也要强行拼上全局章节前缀
                chunks.append(global_chapter_prefix + seg)
            else:
                # 提取条号作为前缀
                title_match = re.match(r'(第[一二三四五六七八九十百]+条[^\n]*)', seg)
                prefix = title_match.group(1) + "\n" if title_match else ""
                body = seg[len(prefix):]
                paragraphs = [p.strip() for p in re.split(r'\n+', body) if p.strip()]
                # 【修改】初始块拼上全局前缀
                current = global_chapter_prefix + prefix
                for para in paragraphs:
                    if len(current) + len(para) <= chunk_size:
                        current += para + "\n"
                    else:
                        if current.strip():
                            chunks.append(current.strip())
                        # 【修改】新开的块拼上全局前缀
                        current = global_chapter_prefix + prefix + para + "\n"
                if current.strip():
                    chunks.append(current.strip())
        if chunks:
            return chunks

    # ---------- 尝试 2：按“一、”“（一）”编号切 ----------
    # 【修复】之前这段代码被错误地缩进到了 if chunks: 里面，导致永远无法执行。现在已经拉出来。
    numbered_pattern = r'(?=^[一二三四五六七八九十]+、)|(?=^（[一二三四五六七八九十]+）)'
    if re.search(numbered_pattern, text, re.MULTILINE):
        segments = re.split(numbered_pattern, text, flags=re.MULTILINE)
        chunks = []
        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue
            if len(seg) <= chunk_size:
                # 【修改】拼上全局前缀
                chunks.append(global_chapter_prefix + seg)
            else:
                # 超长段落回退到段落合并（带重叠）
                paras = [p.strip() for p in re.split(r'\n+', seg) if p.strip()]
                # 【修改】初始块拼上全局前缀
                current = global_chapter_prefix
                for para in paras:
                    if len(current) + len(para) <= chunk_size:
                        current += para + "\n"
                    else:
                        if current.strip():
                            chunks.append(current.strip())
                        # 硬切超长单段
                        while len(para) > chunk_size:
                            # 【修改】硬切也带上全局前缀
                            chunks.append(current + para[:chunk_size])
                            para = para[chunk_size - overlap:]
                        # 【修改】新块拼上全局前缀
                        current = global_chapter_prefix + para + "\n"
                if current.strip():
                    chunks.append(current.strip())
        if chunks:
            return chunks

    # 按连续换行符切分成段落，并去掉空白段落
    # re.split(r'\n+', text)：使用正则表达式 \n+（匹配一个或多个连续的换行符）把长文本切断
    # paragraphs = []
    #  for p in re.split(r'\n+', text):
    #      if p.strip():                     # 如果去掉首尾空白后不是空字符串
    #          paragraphs.append(p.strip())  # 把清理后的段落加进去
    paragraphs = [p.strip() for p in re.split(r'\n+', text) if p.strip()]

    chunks = []
    current_chunk = global_chapter_prefix

    for para in paragraphs:
        # 如果当前块加上新段落不超过上限，就合并
        if len(current_chunk) + len(para) <= chunk_size:
            current_chunk += para + "\n"
        else:
            # 超了就把当前的存起来，开始新块
            # 【修改】确保不把只有前缀的空块存进去
            if current_chunk.strip() and current_chunk.strip() != global_chapter_prefix.strip():
                chunks.append(current_chunk.strip())
            # 如果单段就超过上限，只能硬切
            while len(para) > chunk_size:
                # 【修改】硬切带上前缀
                chunks.append(current_chunk + para[:chunk_size])
                para = para[chunk_size - overlap:]
            current_chunk = global_chapter_prefix + para + "\n"

    if current_chunk.strip() and current_chunk.strip() != global_chapter_prefix.strip():
        chunks.append(current_chunk.strip())

    return chunks


# 新增：尝试读取一个全局的元数据映射表
def load_metadata_mapping():
    mapping_file = BACK_DIR / "data" / "metadata.json"
    if mapping_file.exists():
        # 读取并解析 JSON
        with open(mapping_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def extract_policy_info(filename, content, metadata_mapping):
    """从文件名和正文中提取元数据"""
    # 1. 尝试从手动配置的 mapping 中读取
    info = metadata_mapping.get(filename, {})

    # 2. 提供默认值
    # 这几行全部是 info.get("键名", 默认值) 的语法。如果 JSON 里配了，就用 JSON 里的；如果没配，就用后面的默认值策略
    doc_id = info.get("document_id", filename.replace(".txt", ""))
    title = info.get("title", content.split('\n')[0].strip()[:50])  # 按换行符切开，取第 0 个元素,默认取第一行作标题,并截取50个字符
    source_url = info.get("source_url", "http://example.com/unknown")
    city = info.get("city", "未知")
    policy_no = info.get("policy_no", "未知")

    # 3. 简单的正则匹配发文字号 (如：深人社规〔2023〕1号)
    if policy_no == "未知":
        # [\u4e00-\u9fa5]：匹配任意一个中文字符
        # {2,5}：连续匹配 2 到 5 个中文字符
        # 〔\d{4}〕：匹配年份，比如 〔2025〕
        # \d+号：匹配数字加“号”，比如 9号
        # TODO
        match = re.search(r'[\u4e00-\u9fa5]{2,5}〔\d{4}〕\d+号', content)
        if match:
            policy_no = match.group(0)

    return {
        "topics": info.get("topics", []),
        "audiences": info.get("audiences", []),
        "document_type": info.get("document_type", "政策原文"),
        "effective_from": info.get("effective_from"),
        "effective_to": info.get("effective_to"),
        "verified_at": info.get("verified_at"),
        "scope_note": info.get("note", ""),
        "document_id": doc_id,
        "title": title,
        "source_url": source_url,
        "city": city,
        "policy_no": policy_no,
        # 2026-11-16：旧默认说明保留供学习；现改为读取核验结果，缺失时不认定有效。
        # 暂时默认为现行
        "status": info.get("status", "待核验"),
    }


def process_file(file_path, metadata_mapping):
    """处理单个文件并入库"""
    filename = os.path.basename(file_path)
    print(f" 正在处理: {filename}")

    with open(file_path, 'r', encoding='utf-8') as f:
        raw_content = f.read()

    # 2026-11-17：入库前做检索文本归一化，只影响送进切分/Embedding 的文本，不改 data/raw 原文。
    #   - 删掉独占一行的"来源：https://..."，URL 已在 metadata.source_url 里，进正文只会污染向量与 BM25 词表
    #   - 繁体转简体，否则 020（澳门）这类繁体原文与简体提问在稀疏检索上完全对不上
    # 原文文件字节保持不变，所以 eval/run_hit3.py 的 raw_file_sha256 校验仍然有效。
    content = normalize_for_index(raw_content)
    text_normalized = content != raw_content

    # 获取基础元数据
    # 输入filename：当前文件的文件名（如 "guangzhou_policy.txt"）
    # 输入content：文件的全部纯文本（用来做备用正则提取）
    # 输入metadata_mapping：全局的配置文件字典
    meta = extract_policy_info(filename, content, metadata_mapping)

    # 文本切分
    chunks = chunk_text(content)

    if not chunks:
        return
    if not EMBEDDING_API_KEY:
        raise RuntimeError("请先在 BACK/.env 中配置 EMBEDDING_API_KEY")

    # 获取向量
    print(f" 正在请求 Embedding API 生成 {len(chunks)} 个向量...")
    EMBEDDING_BATCH_SIZE = 10  # 保守值，适配 text-embedding-v4 的 10 条上限
    vectors = []
    for i in range(0, len(chunks), EMBEDDING_BATCH_SIZE):
        batch_chunks = chunks[i:i + EMBEDDING_BATCH_SIZE]
        batch_response = embed_client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=batch_chunks
        )
        # 按 index 排序后取出 embedding
        # 用每个元素的 index 字段作为排序依据，从小到大排
        # sorted 是 Python 内置函数，作用是对可迭代对象排序，返回一个新列表
        batch_vectors = [d.embedding for d in sorted(batch_response.data, key=lambda x: x.index)]
        vectors.extend(batch_vectors)

    # 发了 N 个 chunk 去请求向量，就应该返回 N 条向量
    # any 是 Python 内置函数，接收一个可迭代对象（列表、生成器等），只要里面有一个元素为真，就返回 True；全部为假才返回 False
    if len(vectors) != len(chunks) or any(len(vector) != EMBEDDING_DIM for vector in vectors):
        raise ValueError("Embedding 返回数量或维度与配置不一致，请检查 EMBEDDING_MODEL / EMBEDDING_DIM")

    # 新增：生成稀疏向量。必须和 chunk 一一对应，所以先对每个 chunk 做 jieba 分词，
    # 再用同一个 BM25 模型批量生成。顺序与 chunks 一致，后面用下标 i 对齐。
    tokenized_chunks = [_tokenize_for_bm25(c) for c in chunks]
    sparse_embeddings = list(sparse_model.embed(tokenized_chunks))

    # 构造 Qdrant 所需的 Points
    points = []
    # zip(chunks, vectors)：把两个列表“拉链式”配对，每次取一个 (chunk, vector) 元组。前提是两者长度相同，而前面已经校验过了
    # enumerate(...)：给每次迭代加一个序号 i，从 0 开始
    # for i, (chunk, vector) in ...：同时拿到序号 i、当前 chunk 文本、当前 chunk 的向量
    # zip 是 Python 内置函数，把多个列表按位置一对一配对，返回一个迭代器
    for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
        # 简单的章节标题提取：如果 chunk 里包含 "第X条" 开头，提取出来
        # [\u4e00-\u9fa5]+：一个或多个中文字符（Unicode 汉字区间）
        # re.MULTILINE：让 ^ 匹配每一行的行首，而不只是整个字符串的开头。因为 chunk 是多行文本，章节标题可能不在第一行
        section_match = re.search(r'^(第[\u4e00-\u9fa5]+条.*)', chunk, re.MULTILINE)
        section_title = section_match.group(1)[:20] if section_match else f"片段 {i}"

        # 可读的 chunk_id 放进 payload，用于前端展示和引用溯源
        readable_chunk_id = f"{meta['document_id']}_{i}"

        # Qdrant 是使用 Rust 写的高性能向量数据库，Python 端通过 HTTP 和它通信
        # PointStruct 是官方 SDK 提供的数据模型
        # 它规定了往数据库里塞的一条数据，只能包含这三样东西：唯一 ID、向量、载荷（Payload）。多一个字段都不行
        points.append(
            # 创建一个 PointStruct 对象
            models.PointStruct(
                # 用 UUID5 生成合法且稳定的 Point ID
                id=str(uuid5(NAMESPACE_URL, readable_chunk_id)),
                # 向量字段改成命名向量字典：dense 用稠密向量，sparse 用稀疏向量
                vector={
                    "dense": vector,
                    "sparse": models.SparseVector(
                        indices=sparse_embeddings[i].indices.tolist(),
                        values=sparse_embeddings[i].values.tolist(),
                    ),
                },
                payload={
                    "topics": meta["topics"],
                    "audiences": meta["audiences"],
                    "document_type": meta["document_type"],
                    "effective_from": meta["effective_from"],
                    "effective_to": meta["effective_to"],
                    "verified_at": meta["verified_at"],
                    "scope_note": meta["scope_note"],
                    "text": chunk,
                    "source": filename,
                    "chunk_index": i,  # 块索引，删除旧块时要用到
                    "chunk_id": readable_chunk_id,
                    # 塞入所有需要的元数据
                    "document_id": meta["document_id"],
                    "title": meta["title"],
                    "policy_no": meta["policy_no"],  # 发文字号
                    "city": meta["city"],
                    "source_url": meta["source_url"],
                    "status": meta["status"],
                    "section_title": section_title,  # 章节名（例如“第五条”）
                    # 该块文本是否经过繁简/溯源行归一化，便于回溯与排查
                    "text_normalized": text_normalized
                }
            )
        )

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
        # 告诉 delete 方法“不是给你一串 ID，而是按条件删除”。内部必须持有一个 Filter 对象
        points_selector=models.FilterSelector(
            # Filter：它内部持有一个条件列表（must、should、must_not），每个条件是一个 FieldCondition 对象
            filter=models.Filter(
                # FieldCondition 是最小单元：描述单个字段的匹配规则
                # must=[...] 表示两个条件必须同时满足
                must=[
                    # key="source"：看 payload 里的 source 字段
                    # match=models.MatchValue(value=filename)：要求这个字段的值精确等于当前文件名
                    models.FieldCondition(key="source", match=models.MatchValue(value=filename)),
                    # key="chunk_index"：看 payload 里的 chunk_index 字段（就是切块时的序号 i）
                    # range=models.Range(gte=len(points))：要求 chunk_index >= len(points)
                    # gte：大于等于（greater than or equal）
                    # gt：大于
                    # gt：大于
                    # lt：小于
                    models.FieldCondition(key="chunk_index", range=models.Range(gte=len(points))),
                ])),
        wait=True,
    )
    print(f"  已入库 {len(points)} 个数据块")


def main():
    # 先校验资料清单，校验失败时不得删除原有集合；本函数不会被改造脚本自动调用。
    from gba_policy.corpus import validate_corpus_files
    validate_corpus_files()
    # 1. 调试阶段：每次重新入库前，先删掉旧集合，保证数据干净
    # 强制重置：保证每次都是干净的环境
    if qdrant.collection_exists(COLLECTION_NAME):
        qdrant.delete_collection(COLLECTION_NAME)
        print(f" 已删除旧集合: {COLLECTION_NAME}")

    # 初始化向量库集合
    init_collection()

    # 2. 读取整理好的 metadata.json
    metadata_mapping = load_metadata_mapping()  # 尝试读取一个全局的元数据映射表 ,存入metadata_mapping
    if not metadata_mapping:
        print(" 警告：未找到 data/metadata.json，将使用默认元数据。")

    # 固定到 BACK/data/raw，PyCharm 运行目录不影响文档导入。
    raw_dir = BACK_DIR / "data" / "raw"

    # 找 txt 文件
    txt_files = list(raw_dir.glob("*.txt"))

    if not txt_files:
        print(" 未在 data/raw 目录下找到 .txt 文件，请先放入测试数据！")
    else:
        for file in txt_files:
            process_file(str(file), metadata_mapping)
        print(" 所有文档处理完毕！")
    # 关闭QdrantClient 实例
    qdrant.close()
    # 关闭OpenAIEmbeddings 实例
    embed_client.close()


if __name__ == "__main__":
    main()
