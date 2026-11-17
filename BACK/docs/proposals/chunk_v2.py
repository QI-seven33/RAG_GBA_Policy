"""切分草案 v2（可独立运行，不接线上流程）。

用法：
    python BACK/docs/proposals/chunk_v2.py

它只读 data/raw 下的 20 份资料，在内存里切分并打印诊断，
不写数据库、不请求 Embedding、不修改现有 chunk_text。

设计目标（对应已实测的 5 个问题）：
1. 章/条路径动态继承 —— 修 003/005/009/015 全部块被打上"第一章"（100/374 块错标）。
2. 标题不独立成块 —— 修 19 个"五、其他事项"式纯标题块。
3. 逻辑单元优先、短文整篇保留 —— 修 30.5% 的块不足 100 字、最短 6 字。
4. FAQ 按"问题+答案"成组 —— 修 019 问句落在块尾、答案落在下一块开头。
5. 短资料整篇成块 —— 014 只有 246 字，必须是一块，否则评测 P014 的四类资格永远凑不齐。

核心算法是"递归打包"，不是"按层级挑选"：
    render(node) 能装进一块 -> 整块输出
    装不下 -> 下钻子节点，父节点的标题+直接正文作为导语并入第一个子块
这样保证全文不丢字，也不会产生只有标题没有正文的块。

职责边界：本文件只负责"切分 + 结构路径"，不负责"政策标题/适用地域"。
标题与地域应由 ingest 在拼向量化文本时补上（见 proposal 文档第 3 节）。
"""

from dataclasses import dataclass, field
import re

# ---------------------------------------------------------------- 结构识别

# 层级数字越小越"大"，只用于判断包含关系。
_HEAD_PATTERNS = [
    (1, re.compile(r"^第[一二三四五六七八九十百]+章[^\n]*$")),
    (2, re.compile(r"^第[一二三四五六七八九十百]+节[^\n]*$")),
    (3, re.compile(r"^第[一二三四五六七八九十百]+条[^\n]*$")),
    (4, re.compile(r"^[一二三四五六七八九十]+、[^\n]*$")),
    (5, re.compile(r"^（[一二三四五六七八九十]+）[^\n]*$")),
    (6, re.compile(r"^（\d+）[^\n]*$")),
    (7, re.compile(r"^\d+[.．、][^\n]*$")),
]

# 无编号但独立成行的小标题，例如 002 的"名词解释"、020 的"申请条件"。
_STANDALONE_HEADING_MAX = 15
_SENTENCE_PUNCT = re.compile(r"[。；，,;：:！!？?]")
_DATE_LINE = re.compile(r"^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$")
_ORG_SUFFIX = ("局", "厅", "部", "委员会", "办公室", "中心", "银行", "人民政府")


def _is_standalone_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > _STANDALONE_HEADING_MAX:
        return False
    if _SENTENCE_PUNCT.search(s):
        return False
    if s.startswith(("来源", "注：", "注:", "（", "(", "【")):
        return False
    # 落款日期、发文机关名不是章节标题，误判会切出 20~50 字的碎片块（010、016 都出现过）
    if _DATE_LINE.match(s) or re.search(r"\d", s):
        return False
    if s.endswith(_ORG_SUFFIX):
        return False
    return True


def _marker_level(line: str) -> int | None:
    for level, pattern in _HEAD_PATTERNS:
        if pattern.match(line.strip()):
            return level
    return None


@dataclass
class _Node:
    level: int
    title: str
    body: list[str] = field(default_factory=list)
    children: list["_Node"] = field(default_factory=list)

    def render(self) -> str:
        """本节点及其全部后代的原样文本。"""
        parts = [self.title] if self.title else []
        parts.extend(self.body)
        for child in self.children:
            parts.append(child.render())
        return "\n".join(p for p in parts if p and p.strip())

    def head(self) -> str:
        """只有自己的标题与直接正文，不含子节点。"""
        parts = [self.title] if self.title else []
        parts.extend(self.body)
        return "\n".join(p for p in parts if p and p.strip())


def _build_tree(lines: list[str]) -> _Node:
    root = _Node(level=0, title="")
    stack: list[_Node] = [root]
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        level = _marker_level(stripped)
        if level is None and _is_standalone_heading(stripped):
            level = 4  # 与"一、"同级，作为独立小节
        if level is None:
            stack[-1].body.append(stripped)
            continue
        while stack[-1].level >= level and len(stack) > 1:
            stack.pop()
        node = _Node(level=level, title=stripped)
        stack[-1].children.append(node)
        stack.append(node)
    return root


# ---------------------------------------------------------------- 递归打包

@dataclass
class _Block:
    """切分中间结果：结构路径 + 正文。"""
    path: str
    parent: str
    text: str


_PATH_SEGMENT_MAX = 26


def _join_path(titles: list[str]) -> str:
    """把章/条/项目名拼成路径；过长的标题截断，避免前缀吃掉正文预算。"""
    parts = []
    for t in titles:
        t = t.strip()
        parts.append(t if len(t) <= _PATH_SEGMENT_MAX else t[:_PATH_SEGMENT_MAX] + "…")
    return " > ".join(parts)


def _emit(node: _Node, ancestors: list[str], chunk_size: int, overlap: int) -> list[_Block]:
    """把一棵子树切成若干块；返回块的路径与正文（尚未加【】前缀）。

    注意：path 只放**祖先**路径，不含 node 自己的标题——标题已经是块正文的第一行，
    再拼进前缀会重复（旧实现里"【第三十一条…】\\n第三十一条…"就是这样来的）。
    """
    path = _join_path(ancestors)
    parent = _join_path(ancestors[:-1])

    full = node.render()
    if len(full) + len(path) + 4 <= chunk_size:
        return [_Block(path=path, parent=parent, text=full)]

    child_ancestors = ancestors + ([node.title] if node.title else [])
    head = node.head()
    parts: list[_Block] = []
    for child in node.children:
        parts.extend(_emit(child, child_ancestors, chunk_size, overlap))

    if head:
        # 父节点的标题+直接正文必须保留：优先并入第一个子块，避免产生纯标题块。
        if parts and len(parts[0].text) + len(head) + 1 <= chunk_size:
            parts[0].text = head + "\n" + parts[0].text
        else:
            parts.insert(0, _Block(path=path, parent=parent, text=head))

    if not parts:
        # 没有子节点但自身超长：按段落拆
        return _split_text(head or full, path, parent, chunk_size, overlap)
    return parts


def _split_text(text: str, path: str, parent: str, chunk_size: int, overlap: int) -> list[_Block]:
    """单个超长文本按段落拆分，仅在必须硬切时使用 overlap。"""
    prefix_len = len(path) + 4
    budget = max(chunk_size - prefix_len, 200)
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


def _merge_short(blocks: list[_Block], chunk_size: int, min_chars: int) -> list[_Block]:
    """把过短的块并入同一父路径下的下一块，避免碎片块。

    只合并路径完全相同的相邻块（通常就是同一章下的连续短条文），
    合并后仍沿用该路径，不会把"第二章"的内容挂到"第一章"下。
    """
    merged: list[_Block] = []
    carry: _Block | None = None
    for block in blocks:
        if carry is not None:
            if (
                carry.path == block.path
                and len(carry.text) < min_chars
                and len(carry.text) + len(block.text) + 1 <= chunk_size
            ):
                carry = _Block(
                    path=carry.path,
                    parent=carry.parent,
                    text=carry.text + "\n" + block.text,
                )
                continue
            merged.append(carry)
        carry = block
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
    questions = [ln for ln in lines if _QUESTION_LINE.match(ln.strip())]
    has_article = any(_marker_level(ln.strip()) in (1, 3, 4) for ln in lines)
    return len(questions) >= 3 and not has_article


def _chunk_faq(lines: list[str], doc_title: str, chunk_size: int, overlap: int) -> list[str]:
    """问题与答案成组；答案过长时按段落切，每个子块都带原问题。"""
    units: list[tuple[str, list[str]]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped == doc_title:
            continue
        if _QUESTION_LINE.match(stripped):
            units.append((stripped, []))
        elif units:
            units[-1][1].append(stripped)
        else:
            units.append((doc_title, [stripped]))  # 首个问题之前的导语

    chunks: list[str] = []
    for question, answer_lines in units:
        block = f"{question}\n" + "\n".join(answer_lines)
        if len(block) <= chunk_size:
            chunks.append(block.strip())
            continue
        current = question + "\n"
        for para in answer_lines:
            if len(current) + len(para) <= chunk_size:
                current += para + "\n"
            else:
                if current.strip() != question:
                    chunks.append(current.strip())
                current = question + "\n" + para + "\n"
        if current.strip() != question:
            chunks.append(current.strip())
    return chunks


# ---------------------------------------------------------------- 主函数

def chunk_policy_text(
    text: str,
    chunk_size: int = 1200,
    min_chars: int = 120,
    overlap: int = 100,
) -> list[str]:
    """按"逻辑单元优先、长度受限"的方式切分政策正文。

    参数：
        chunk_size: 单块上限（含路径前缀），建议 1200，与现有默认一致。
        min_chars : 小于该长度的块尝试与同父下一块合并，避免碎片块。
        overlap   : 仅在单个段落仍超长、必须硬切时使用的重叠字数。
    """
    if not 0 <= overlap < chunk_size:
        raise ValueError("要求 0 <= overlap < chunk_size")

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
    blocks = _emit(root, [], chunk_size, overlap)
    blocks = _merge_short(blocks, chunk_size, min_chars)
    return [_wrap(b) for b in blocks]


# ---------------------------------------------------------------- 自检入口

if __name__ == "__main__":
    import sys
    from statistics import median
    from pathlib import Path

    BACK = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(BACK / "src"))
    from gba_policy.text_normalize import normalize_for_index  # noqa: E402

    raw_dir = BACK / "data" / "raw"
    total = short = headings = lost = 0
    print(f"{'文件':<9}{'字数':>7}{'块数':>5}{'中位':>6}{'最短':>5}{'最长':>6}{'正文丢失':>8}")
    print("-" * 48)
    for path in sorted(raw_dir.glob("*.txt")):
        text = normalize_for_index(path.read_text(encoding="utf-8"))
        chunks = chunk_policy_text(text)
        lens = [len(c) for c in chunks]
        total += len(chunks)
        short += sum(1 for n in lens if n < 100)
        for c in chunks:
            body = re.sub(r"^【[^】]*】\s*", "", c).strip()
            if "\n" not in body and len(body) < 25:
                headings += 1
        # 覆盖率自检：块里出现的关键字行数不应少于原文（近似判断有没有丢正文）
        missing = sum(
            1 for line in text.splitlines()
            if len(line.strip()) > 20 and line.strip() not in "\n".join(chunks)
        )
        lost += missing
        print(
            f"{path.name:<9}{len(text):>7}{len(chunks):>5}{median(lens):>6.0f}"
            f"{min(lens):>5}{max(lens):>6}{missing:>8}"
        )

    print("-" * 48)
    print(f"合计 {total} 块；<100 字 {short} 块；疑似纯标题块 {headings} 块；疑似丢失行 {lost}")
