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
from gba_policy.text_normalize import normalize_for_index, to_simplified
from gba_policy.config import (
    QDRANT_URL, COLLECTION_NAME,
    EMBEDDING_BASE_URL, EMBEDDING_API_KEY, EMBEDDING_MODEL, EMBEDDING_DIM
)
# 新增：新版结构化切分依赖的数据类
from dataclasses import dataclass, field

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


# 以下为【新版结构化切分 v2】代码，旧版 chunk_text 完整保留在上供学习对比
# 核心能力：动态章节路径、递归语义打包、FAQ问答成组、短块合并、杜绝纯标题块

# ---------------------------------------------------------------- 结构识别

# 层级数字越小越"大"，只用于判断包含关系。
_HEAD_PATTERNS = [
    (1, re.compile(r"^第[一二三四五六七八九十百]+章[^\n]*$")),  # level=1  第X章
    (2, re.compile(r"^第[一二三四五六七八九十百]+节[^\n]*$")),  # level=2  第X节
    (3, re.compile(r"^第[一二三四五六七八九十百]+条[^\n]*$")),  # level=3  第X条
    (4, re.compile(r"^[一二三四五六七八九十]+、[^\n]*$")),  # level=4  一、二、三、
    (5, re.compile(r"^（[一二三四五六七八九十]+）[^\n]*$")),  # level=5  （一）（二）
    (6, re.compile(r"^（\d+）[^\n]*$")),  # level=6  （1）（2）
    (7, re.compile(r"^\d+[.．、][^\n]*$")),  # level=7  1. 2．3、
]

# 无编号但独立成行的小标题，例如 002 的"名词解释"、020 的"申请条件"。
# 无编号小标题，最多允许 15 个字符
_STANDALONE_HEADING_MAX = 15
# 只要这一行里面有句子标点，就不是小标题
_SENTENCE_PUNCT = re.compile(r"[。；，,;：:！!？?]")
# 单独一行的日期，直接排除，不识别为标题
_DATE_LINE = re.compile(r"^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$")
# 只要一行文字**结尾是这些机关名字**，就不是小标题。
_ORG_SUFFIX = ("局", "厅", "部", "委员会", "办公室", "中心", "银行", "人民政府")


def _is_standalone_heading(line: str) -> bool:
    """
    判断一行文本是否是【无编号独立小标题】，例如：名词解释、申请条件
    这类标题没有“第X章、一、”这种编号，但是单独成行，需要识别进大纲树
    返回 True = 是独立小标题；False = 不是，属于普通正文
    """
    # 去除该行首尾空白（空格、换行）
    s = line.strip()

    # 规则1：空行，或者文字长度超过设定上限（15字）→ 不是小标题
    # 真正的裸小标题一般很短，长句子直接判定为正文
    if not s or len(s) > _STANDALONE_HEADING_MAX:
        return False

    # 规则2：行内包含句子标点（。，？！：；等）→ 不是小标题
    # 标题一般不带句点、逗号、问号这类句子标点，带了大概率是正文句子
    if _SENTENCE_PUNCT.search(s):
        return False

    # 规则3：以这些前缀开头，属于注释、备注、引用，不是小标题
    # 来源、注：、括号说明、【】备注这类，直接排除
    if s.startswith(("来源", "注：", "注:", "（", "(", "【")):
        return False

    # 规则4：整行是落款日期，或者行里面包含任意数字 → 不是小标题
    # 政策文末经常单独一行写日期；带数字的行容易是批次、编号、金额，一般不作为裸标题
    if _DATE_LINE.match(s) or re.search(r"\d", s):
        return False

    # 规则5：结尾是机关单位后缀（局、厅、部、人民政府等）→ 发文落款，不是小标题
    if s.endswith(_ORG_SUFFIX):
        return False

    # 上面所有过滤条件全部不命中，判定为独立小标题
    return True


def _marker_level(line: str) -> int | None:
    """
    检测一行文本是不是【带编号的大纲标题】（第X章 / 第X条 / 一、 / （一）这类）
    如果是，返回对应的层级 level 数字；不是就返回 None
    level 数字越小 = 标题层级越高（章 > 节 > 条 > 一、 >（一）…）
    """
    # 遍历标题规则表 _HEAD_PATTERNS，里面每一项是 (层级编号, 编译好的正则)
    for level, pattern in _HEAD_PATTERNS:
        # line.strip()：去掉本行首尾空格、换行
        # pattern.match()：正则【从行首开始匹配】，必须整行开头就符合这个标题格式
        if pattern.match(line.strip()):
            # 匹配上了，直接返回这个标题对应的层级
            return level
    # 循环走完，所有正则都没匹配上 → 不是带编号的标题，返回 None
    return None


@dataclass
class _Node:
    level: int  # 层级编号，1=章、2=节、3=条 …… 和 _marker_level 返回的level对应
    title: str
    body: list[str] = field(default_factory=list)  # 挂在这个标题下面、不属于子标题的直接正文
    children: list["_Node"] = field(default_factory=list)  # 子标题节点列表（子章节、子条款）

    def render(self) -> str:
        """本节点及其全部后代的原样文本。"""
        # 先把自己标题放进列表（标题不为空才加）
        parts = [self.title] if self.title else []
        # 追加属于自己的直接正文
        parts.extend(self.body)
        # 递归遍历每一个子节点，把子节点完整内容也加进来
        for child in self.children:
            parts.append(child.render())
        # 用换行拼接，过滤掉空字符串、全空白内容
        return "\n".join(p for p in parts if p and p.strip())

    def head(self) -> str:
        """只有自己的标题与直接正文，不含子节点。"""
        parts = [self.title] if self.title else []
        parts.extend(self.body)
        return "\n".join(p for p in parts if p and p.strip())


# 一行一行遍历文档文本，用栈（stack）算法，自动把平铺的文本行，组装成一棵层级大纲树（_Node 树）
def _build_tree(lines: list[str]) -> _Node:
    # 创建根节点 root，level=0，标题为空，是一个虚拟顶层节点，不代表文档里的内容
    root = _Node(level=0, title="")
    # 栈，用来跟踪当前路径上的标题节点；一开始栈里只有根节点
    stack: list[_Node] = [root]
    # 遍历文档文本的每一行
    for line in lines:
        stripped = line.strip()  # 去掉前后空格换行
        if not stripped:  # 空行直接跳过，不处理
            continue
        # 第一步：调用_marker_level函数判断这一行是不是【带编号标题】，拿到level，不是返回None
        level = _marker_level(stripped)
        # 第二步：调用_is_standalone_heading函数判断如果不是编号标题，再判断是不是【无编号独立小标题】（名词解释、申请条件）
        if level is None and _is_standalone_heading(stripped):
            level = 4  # 与"一、"同级，作为独立小节
        # 分支A：level仍然是None → 既不是编号标题，也不是裸小标题 = 普通正文
        if level is None:
            # stack[-1] 代表栈最顶上的节点：当前正在生效的最近一级标题
            # 正文加到这个标题的 body 列表里
            stack[-1].body.append(stripped)
            continue
        # 分支B：这一行是标题（有level）
        # 【核心while循环：向上退栈】
        # 只要栈顶节点的层级 >= 当前标题层级，并且栈不止剩下根节点，就弹出栈顶
        # 作用：找到这个标题的父节点
        while stack[-1].level >= level and len(stack) > 1:
            stack.pop()
        node = _Node(level=level, title=stripped)
        stack[-1].children.append(node)
        stack.append(node)
    # 所有行处理完成，返回虚拟根节点，整棵树都挂在root.children下面
    return root


# ---------------------------------------------------------------- 递归打包

@dataclass
class _Block:
    """切分中间结果：结构路径 + 正文。"""
    path: str
    parent: str
    text: str


_PATH_SEGMENT_MAX = 26


# 把层级标题列表用 `>` 拼接成路径，每一段标题太长就截断加省略号
def _join_path(titles: list[str]) -> str:
    """把章/条/项目名拼成路径；过长的标题截断，避免前缀吃掉正文预算。"""
    parts = []
    for t in titles:
        t = t.strip()
        parts.append(t if len(t) <= _PATH_SEGMENT_MAX else t[:_PATH_SEGMENT_MAX] + "…")
    return " > ".join(parts)


# 递归遍历一个树节点，把内容拆成 `_Block`，控制块大小，尽量把父标题 + 紧贴正文塞到第一个子块，防止单独只剩标题的空块，超长就拆分
def _emit(node: _Node, ancestors: list[str], chunk_size: int, overlap: int, soft_limit: int = 1000) -> list[_Block]:
    """把一棵子树切成若干块；返回块的路径与正文（尚未加【】前缀）。

    注意：path 只放**祖先**路径，不含 node 自己的标题——标题已经是块正文的第一行，
    再拼进前缀会重复（旧实现里"【第三十一条…】\n第三十一条…"就是这样来的）。
    """
    # ancestors：当前节点的所有上层标题列表（祖先链）
    # 拼成 path 和 parent 路径字符串
    path = _join_path(ancestors)
    parent = _join_path(ancestors[:-1])

    # render() = 当前节点 + 所有子节点完整全部文本
    full = node.render()

    # 情况1：整棵子树全部内容很小，加上路径前缀长度还没超上限 → 直接打包成一个块返回
    # 公式：len(full) + len(path) + 4 = 正文长度 + 路径文字长度 + 包装符号 + 换行的固定开销
    if len(full) + len(path) + 4 <= soft_limit:
        return [_Block(path=path, parent=parent, text=full)]

    # 内容太长，不能一块装下：准备递归处理子节点
    # 子节点的祖先链 = 原来的祖先 + 当前节点标题（如果有标题）
    child_ancestors = ancestors + ([node.title] if node.title else [])
    # head() = 只有当前节点标题+自己直接正文，不含子节点内容
    head = node.head()
    parts: list[_Block] = []
    # 递归遍历所有子节点，把子节点产出的所有块收集进来
    # soft_limit 必须继续往下传：漏传的话递归层永远吃默认 800，调用方传入的
    # soft_limit（消融实验里要试 600/1200）会被静默忽略，实验数据不可信。
    for child in node.children:
        parts.extend(_emit(child, child_ancestors, chunk_size, overlap, soft_limit))

    # 没有子节点，但是head内容超长：调用文本分割函数，按段落切分、带重叠
    if not parts:
        return _split_text(head or full, path, parent, chunk_size, overlap)

    # head 不为空（本节点有标题/直属正文）
    if head:
        # 优先策略：如果已经有子块，并且塞得下，把head拼到第一个子块的最前面，避免单独一个只有标题的块
        if parts and len(parts[0].text) + len(head) + len(parts[0].path) + 5 <= chunk_size:
            parts[0].text = head + "\n" + parts[0].text
        else:
            # 塞不下，就单独新建一个块插在最前面
            parts.insert(0, _Block(path=path, parent=parent, text=head))

    return parts


# 把超长文本按段落切分，预留前缀空间，段落内部超限时带重叠切割，返回由 _Block 组成的列表。
def _split_text(text: str, path: str, parent: str, chunk_size: int, overlap: int) -> list[_Block]:
    """单个超长文本按段落拆分，仅在必须硬切时使用 overlap。"""
    prefix_len = len(path) + 4
    budget = max(chunk_size - prefix_len, 200)
    # overlap 必须小于 budget：否则下面的 para[budget - overlap:] 会切到负索引，
    # 这一轮只前进 (budget - overlap) 个字符甚至倒退，轻则丢字、重则死循环。
    # 默认参数（chunk_size=1200、overlap=100、路径 ≤ 约 430 字 → budget ≥ 764）不会触发，
    # 但把 chunk_size 调小做消融时（如 chunk_size=205 + overlap=204 + 长路径）会真的丢内容。
    # 这里直接关掉重叠而不是夹到 budget-1：后者会让每轮只前进 1 个字符，块数爆炸。
    if overlap >= budget:
        overlap = 0
    blocks: list[_Block] = []
    current = ""
    for para in text.splitlines():
        para = para.strip()
        if not para:
            continue
        if len(current) + len(para) + 1 <= budget:
            current += para + "\n"
            continue
        if current.strip():
            blocks.append(_Block(path=path, parent=parent, text=current.strip()))
        while len(para) > budget:
            blocks.append(_Block(path=path, parent=parent, text=para[:budget]))
            para = para[budget - overlap:]
        current = para + "\n"
    if current.strip():
        blocks.append(_Block(path=path, parent=parent, text=current.strip()))
    return blocks


# **合并同路径、相邻、过短的碎片块，能装下就拼在一起，减少太短的小块，返回合并后的 _Block 列表**。
def _merge_short(blocks: list[_Block], chunk_size: int, min_chars: int) -> list[_Block]:
    """把过短的块并入同一父路径下的下一块，避免碎片块。
    只合并路径完全相同的相邻块（通常就是同一章下的连续短条文），
    合并后仍沿用该路径，不会把"第二章"的内容挂到"第一章"下。
    """
    merged: list[_Block] = []  # 存放最终合并完成的块
    carry: _Block | None = None  # “待合并缓存块”，临时接住上一个短块

    for block in blocks:
        # 如果缓存里有上一个待合并的块
        if carry is not None:
            # 判断三个条件：
            # 1. 路径一模一样（保证只合并同一章节下的内容，不跨章节）
            # 2. 缓存块文本太短（小于 min_chars，是碎片）
            # 3. 两个拼起来，加换行符，总长度不超过 chunk_size
            if (
                    carry.path == block.path
                    and len(carry.text) < min_chars
                    and len(carry.text) + len(block.text) + len(block.path) + 5 <= chunk_size
            ):
                # 满足条件 → 合并，生成新的 _Block，继续留在 carry 等待下一个块继续合并
                carry = _Block(
                    path=carry.path,
                    parent=carry.parent,
                    text=carry.text + "\n" + block.text,
                )
                continue  # 直接进入下一轮循环，不放进merged

            # 只要任意一条不满足：缓存块不能再合并，先存入结果列表
            merged.append(carry)

        # 把当前块放到缓存，作为下一轮的待合并块
        carry = block

    # 循环结束，缓存里还剩最后一个块，追加进结果
    if carry is not None:
        merged.append(carry)

    return merged


# ---------------------------------------------------------------- 职责：前缀

def _wrap(block: _Block) -> str:
    """把结构路径拼到块首，块离开文档后仍知道自己属于哪一章/哪一条/哪个补贴项目。"""
    body = block.text.strip()
    if not block.path:
        return body
    return f"【{block.path}】\n{body}"


# ---------------------------------------------------------------- FAQ 分支

_QUESTION_LINE = re.compile(r"^.{2,80}[？?]$")


def _looks_like_faq(lines: list[str]) -> bool:
    """判断整篇文档看起来是不是FAQ问答文档，是就走FAQ解析分支，否则走大纲切块分支"""
    # 收集所有匹配问句正则的行（单独一行、结尾是问号）
    questions = [ln for ln in lines if _QUESTION_LINE.match(ln.strip())]
    # 检查有没有标准大纲标题：章(1)、条(3)、一、(4)这类编号标题
    has_article = any(_marker_level(ln.strip()) in (1, 3, 4) for ln in lines)
    # 规则：问句数量≥3条，并且不存在大纲条款标题 → 判断为FAQ
    return len(questions) >= 3 and not has_article


# 例子：
# 补贴多久到账？
# 提交材料后10个工作日审核。
# 审核通过后，财政统一拨付，一般需要20个工作日。
# 如果遇上月末结账会顺延。

# 如果答案太长，拆成：
# 补贴多久到账？
# 提交材料后10个工作日审核。

# 补贴多久到账？
# 审核通过后，财政统一拨付，一般需要20个工作日。
# 如果遇上月末结账会顺延。
def _chunk_faq(lines: list[str], doc_title: str, chunk_size: int, overlap: int) -> list[str]:
    """问题与答案成组；答案过长时按段落切，每个子块都带原问题。"""
    # units 存 (问题文本, 答案行列表)
    units: list[tuple[str, list[str]]] = []
    for line in lines:
        stripped = line.strip()
        # 空行、文档标题跳过
        if not stripped or stripped == doc_title:
            continue
        # 匹配到问句：新增一组问答单元
        if _QUESTION_LINE.match(stripped):
            units.append((stripped, []))
        # 已经有问答单元，当前行属于上一个问题的答案
        elif units:
            units[-1][1].append(stripped)
        # 在第一个问题之前的导语，用文档标题作为“伪问题”包起来
        else:
            units.append((doc_title, [stripped]))

    chunks: list[str] = []
    for question, answer_lines in units:
        # 拼接问题+全部答案
        block = f"{question}\n" + "\n".join(answer_lines)
        # 整组不大，直接作为一块
        if len(block) <= chunk_size:
            chunks.append(block.strip())
            continue
        # 答案太长，逐段拆分，每一块开头都带上同一个question
        current = question + "\n"
        for para in answer_lines:
            if len(current) + len(para) <= chunk_size:
                current += para + "\n"
            else:
                # 当前块不是只有问题，就保存
                if current.strip() != question:
                    chunks.append(current.strip())
                # 新开一块，依然带上问题
                current = question + "\n" + para + "\n"
        # 循环结束，把最后一段存进去
        if current.strip() != question:
            chunks.append(current.strip())
    return chunks


# ---------------------------------------------------------------- 主函数

def chunk_policy_text(
        text: str,
        chunk_size: int = 1200,
        min_chars: int = 120,
        overlap: int = 100,
        soft_limit: int = 1000,
) -> list[str]:
    """按"逻辑单元优先、长度受限"的方式切分政策正文。

    参数：
        chunk_size: 单块上限（含路径前缀），建议 1200，与现有默认一致。
        min_chars : 小于该长度的块尝试与同父下一块合并，避免碎片块。
        overlap   : 仅在单个段落仍超长、必须硬切时使用的重叠字数。
        soft_limit: 语义打包软阈值。子树不超过它就整块收下，超过才继续下钻到
                    子标题；叶子节点即使超过 soft_limit、只要没超 chunk_size
                    仍整块保留（叶子通常就是一个完整的语义单元）。
                    取 1000 是实测拐点（2026-11-18，16 正例/4 负例）：
                    - 1200（等于不做软限制）：005 末块 1187 字把第二十一到二十七条
                      压在一起，P005 的 dense 排到第 6 名、Hit@3 只有 0.9375。
                    - 800：005 证据块降到 253 字、P005 命中；但 017 的
                      "（一）工作生活补贴 5200 元"和"（二）社保补贴"被拆进两个块，
                      P017 的 Hit@1 由 1 掉到 0（Hit@3 仍是 1）。
                    - 1000：005 已降到 253 字，同时 017 仍是 945 字整块，
                      两题的语义完整性都保住。
    """
    if not 0 <= overlap < chunk_size:
        raise ValueError("要求 0 <= overlap < chunk_size")
    if not 0 < soft_limit <= chunk_size:
        raise ValueError("要求 0 < soft_limit <= chunk_size")

    text = text.strip()
    if not text:
        return []

    # 规则 0：整篇不超过上限就直接整篇成块。
    # 014 只有 246 字，四类资格必须同块，否则评测 P014 永远凑不齐四组证据。
    if len(text) <= chunk_size:
        return [text]

    lines = text.splitlines()
    doc_title = next((ln.strip() for ln in lines if ln.strip()), "")

    # 规则 1：FAQ 型资料按问答成组（019 香港常见问题）
    if _looks_like_faq(lines):
        return _chunk_faq(lines, doc_title, chunk_size, overlap)

    # 规则 2：结构化资料递归打包
    root = _build_tree(lines)
    blocks = _emit(root, [], chunk_size, overlap, soft_limit)
    blocks = _merge_short(blocks, chunk_size, min_chars)
    return [_wrap(b) for b in blocks]


# 新版切分代码结束，以下为原有入库逻辑，全部保留原样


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


def _doc_anchor(title: str, city: str) -> str:
    """文档级锚点：《文件短名》[城市]，只拼在送进 Embedding/BM25 的文本上。

    动机（2026-11-17 实测）：_emit 的 path 只放祖先、不含节点自己标题，避免
    "【第三十一条…】\\n第三十一条…" 重复；副作用是一级标题下的块 path 为空，
    全库 145/220 块的正文里既没有文件名也没有城市。P004 问"广东省促进港澳青年
    在内地九市就业创业条例从哪天施行"，证据块只有 23 字"第三十一条 本条例自
    2024年9月1日起施行。"，稀疏路只能靠"施行"这个高频词硬猜。
    metadata 的 title 常是整串发文机关（最长 99 字），所以要优先取《》里的短名。
    """
    match = re.search(r"《([^》]{2,40})》", title)
    # 没有《》时按 40 字截断，并把截断处残留的"的/等"这类虚词去掉，避免锚点以"…办法的"收尾。
    short = match.group(1) if match else title[:40].rstrip("的等及与和")
    # 020 的 metadata 标题是繁体「聘用初次求職青年之津貼」，不转简的话锚点与简体
    # 提问在 jieba+BM25 上仍然对不上，等于白加。
    short = to_simplified(short)
    city = to_simplified(city)
    return f"《{short}》[{city}]" if city else f"《{short}》"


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

    # 文本切分（默认使用新版结构化切分 v2，如需回退旧版，替换为 chunk_text(content) 即可）
    chunks = chunk_policy_text(content)
    # chunks = chunk_text(content)  # 旧版切分，保留供学习与回退

    if not chunks:
        return
    if not EMBEDDING_API_KEY:
        raise RuntimeError("请先在 BACK/.env 中配置 EMBEDDING_API_KEY")

    # 向量化文本 = 文档锚点 + 块原文；payload["text"] 仍是 chunks 里的原文，
    # 这样引文匹配、前端展示、run_hit3 的 --check-files 哈希都不受影响。
    anchor = _doc_anchor(meta["title"], meta["city"])
    index_texts = [f"{anchor}\n{c}" for c in chunks]

    # 获取向量
    print(f" 正在请求 Embedding API 生成 {len(chunks)} 个向量...")
    EMBEDDING_BATCH_SIZE = 10  # 保守值：部分兼容 OpenAI 协议的 Embedding 服务对单次 input 条数有 10 条上限
    vectors = []
    for i in range(0, len(index_texts), EMBEDDING_BATCH_SIZE):
        batch_chunks = index_texts[i:i + EMBEDDING_BATCH_SIZE]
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
    tokenized_chunks = [_tokenize_for_bm25(c) for c in index_texts]
    sparse_embeddings = list(sparse_model.embed(tokenized_chunks))

    # 构造 Qdrant 所需的 Points
    points = []
    # zip(chunks, vectors)：把两个列表“拉链式”配对，每次取一个 (chunk, vector) 元组。前提是两者长度相同，而前面已经校验过了
    # enumerate(...)：给每次迭代加一个序号 i，从 0 开始
    # for i, (chunk, vector) in ...：同时拿到序号 i、当前 chunk 文本、当前 chunk 的向量
    # zip 是 Python 内置函数，把多个列表按位置一对一配对，返回一个迭代器
    for i, (chunk, vector) in enumerate(zip(chunks, vectors)):
        # 新版切分优先取块首【路径】作为章节标题；旧版回退到匹配"第X条"
        # [\u4e00-\u9fa5]+：一个或多个中文字符（Unicode 汉字区间）
        # re.MULTILINE：让 ^ 匹配每一行的行首，而不只是整个字符串的开头。因为 chunk 是多行文本，章节标题可能不在第一行
        path_match = re.match(r'^【([^】]+)】', chunk.strip())
        if path_match:
            section_title = path_match.group(1)[:30]  # 新版：取结构路径作为章节名
        else:
            section_match = re.search(r'^(第[\u4e00-\u9fa5]+条.*)', chunk, re.MULTILINE)
            # 兜底用文档标题前30字，而不是"片段 0"：一级标题下的块 path 为空，
            # 全库有 71 块会落到这里，前端显示"片段 7"没有任何定位价值。
            section_title = section_match.group(1)[:20] if section_match else meta["title"][:30]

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
                    # gt：小于
                    models.FieldCondition(key="chunk_index", range=models.Range(gte=len(points))),
                ])),
        wait=True,
    )
    print(f"  已入库 {len(points)} 个数据块")


def main():
    # 先校验资料清单，校验失败时不得删除原有集合；本函数不会被改造脚本自动调用。
    from gba_policy.corpus import validate_corpus_files
    validate_corpus_files()
    # 1. 消融实验模式（当前默认）：每次重建前先删集合，保证 220/273 块的对比是干净的。
    #    注意：这一段会让 process_file 里的"按 chunk_index 删除本文件多余旧块"永远不生效
    #    （集合已经空了，没有旧块可删）。
    # 2. 增量更新模式：把下面 3 行注释掉，直接复用现有集合。此时 process_file 内部
    #    会先 upsert 新块，再按 source + chunk_index >= 新块数 删掉该文件的尾部长出来的旧块。
    #    前提是 document_id 不变——point id 是 uuid5(f"{document_id}_{i}")，一旦
    #    document_id 改了，旧点 id 全部对不上，增量删除会漏掉它们。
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
