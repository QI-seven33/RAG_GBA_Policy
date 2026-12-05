import time
import httpx
import asyncio
from langchain_core.tools import tool
from langchain.tools import ToolRuntime
from gba_policy.chat.tool_results import SearchSource, SearchArtifact, PolicySource
from gba_policy.chat.message_utils import content_to_text
from gba_policy.config import DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY
from gba_policy.chat.model_options import deepseek_credentials

llm_base_url = DEEPSEEK_BASE_URL
llm_api_key = DEEPSEEK_API_KEY or "not-configured"

# 并发计数器
# 创建于被导入的时候，所有工具共享，避免每个工具实例都创建一个
DEEPSEEK_SEARCH_SEMAPHORE = asyncio.Semaphore(50)

# 动态导入全局 client，避免 main.py 和 tools.py 循环引用
def get_http_client() -> httpx.AsyncClient:
    from gba_policy.main import http_client
    if http_client is None:
        raise RuntimeError("全局 HTTP Client 未初始化，请检查 main.py 的 lifespan 配置。")
    return http_client

@tool(response_format="content_and_artifact")
async def deepseek_tools_web_search(query: str, count: int = 10) -> tuple[str, SearchArtifact]:
    """联网搜索，获取实时新闻、最新公开信息。直接调用 DeepSeek 官方搜索工具 API。"""

    start = time.monotonic() # 获取一个单调递增的时间戳（不受系统时间调拨影响），用来最后计算耗时 latency_ms
    base_url, api_key = deepseek_credentials()
    url = f"{base_url.rstrip('/')}/v1/tools/search"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "query": query,
        "count": count,
        # 日常搜索只取长摘要（summary），不取网页正文，防止数据过大
        "need_content": False
    }

    try:
        async with DEEPSEEK_SEARCH_SEMAPHORE:
            # 运行时安全地拿到全局连接池，并防止循环导入
            client = get_http_client()
            # 等“从借连接、发请求到收完 DeepSeek 响应的全过程
            resp = await client.post(url, headers=headers, json=payload)
            # raise_for_status() 是 HTTP 响应的“检查站”，状态码不对就直接抛异常，防止错误数据往下流
            resp.raise_for_status()
            # 把 JSON 格式的响应体解析成 Python 字典
            data = resp.json()

        results = data.get("results", [])
        # 这是列表推导式，把 results 里每条原始结果转成 SearchSource 对象，最终得到 sources 列表
        sources = [
            SearchSource(
                url=r["url"],
                title=r.get("title"),
                summary=r.get("summary")  # 直接拿长摘要喂给模型
            ) for r in results
        ]

        # 将结构化结果拼接成给 LLM 阅读的文本上下文
        content_parts = []
        # 在遍历结果的同时自动编号（从 1 开始），i 是编号，r 是元素
        for i, r in enumerate(results, 1):
            content_parts.append(f"[{i}] {r.get('title', '无标题')}\n{r.get('url')}\n{r.get('summary', '')}")
        content = "\n\n".join(content_parts) if content_parts else "未找到相关结果。"

        artifact = SearchArtifact(
            provider="deepseek_server", # 记得和 tool_results 里的定义保持一致
            query=query, # 把用户/模型传进来的原始搜索词原样记录
            execution_status="succeeded", # 执行状态。能走到这里说明请求没抛异常，固定为 "succeeded"
            evidence_status="found" if sources else "empty",
            sources=sources,
            latency_ms=int((time.monotonic() - start) * 1000),
        )
        return content, artifact

    except Exception as e:
        artifact = SearchArtifact(
            provider="deepseek_server",
            query=query,
            execution_status="failed",
            evidence_status="unknown",
            error_code=type(e).__name__,
            latency_ms=int((time.monotonic() - start) * 1000),
        )
        return "", artifact


@tool(response_format="content_and_artifact")
async def search_policy(query: str) -> tuple[str, SearchArtifact]:
    """检索粤港澳大湾区青年就业政策原文和官方办理指南。query 应包含城市或区县、毕业或就业阶段、补贴事项和申请主体；缺少决定性条件时向用户澄清。"""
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


# ────────── 续答用的两个工具 ──────────
# 分工：状态查询只给元数据（发生了什么、查到过哪些块），正文读取按 ID 精确回读。
# 都由模型自己决定要不要调、调几次，不设固定流程，也不新增循环。

PREV_TURN_MAX_BACK = 5       # 最多往回看 5 轮；一次仍只返回被选中的那一轮
PREV_TEXT_LIMIT = 4000       # 上一轮已输出正文的总长上限，按字符计
PREV_TEXT_HEAD = 1200        # 超限时保留的开头
PREV_TEXT_TAIL = 2600        # 超限时保留的结尾（续写位置在这里，不能丢）
CHUNK_BATCH_LIMIT = 5        # 一次最多读 5 个块，按整块返回，不截断单块

_STATUS_LABEL = {"stopped": "生成被中断", "error": "生成出错中断", "done": "已完整结束"}


def _clip_answer_text(text: str) -> tuple[str, str]:
    """返回（用于展示的正文，用于标明待续位置的尾段）。超长时保留开头与结尾。"""
    text = (text or "").strip()
    if len(text) <= PREV_TEXT_LIMIT:
        return text, text
    head = text[:PREV_TEXT_HEAD]
    tail = text[-PREV_TEXT_TAIL:]
    omitted = len(text) - len(head) - len(tail)
    return f"{head}\n……（中间省略 {omitted} 字）……\n{tail}", tail


def _payload_source(payload: dict) -> PolicySource:
    return PolicySource(
        chunk_id=str(payload.get("chunk_id") or ""),
        document_id=payload.get("document_id"),
        title=payload.get("title"),
        section_title=payload.get("section_title"),
        policy_no=payload.get("policy_no"),
        city=payload.get("city"),
        status=payload.get("status"),
        effective_from=payload.get("effective_from"),
        effective_to=payload.get("effective_to"),
        verified_at=payload.get("verified_at"),
        scope_note=payload.get("scope_note"),
        document_type=payload.get("document_type"),
        source_url=payload.get("source_url", ""),
        url=payload.get("source_url", ""),
    )


@tool(response_format="content_and_artifact")
async def get_previous_turn_state(runtime: ToolRuntime, turns_back: int = 1) -> tuple[str, SearchArtifact]:
    """回看之前某一轮问答的执行状态：问了什么、是完成还是被中断、检索过哪些词、命中哪些块ID。

    用户说“继续”“接着说”“刚才没说完”“接着上一轮”，或想先弄明白自己上一轮查到过什么时，先调用本工具。
    这里只返回历史记录与块ID，不返回政策正文；需要正文再用 read_policy_chunk 按ID读取。
    本工具不提供政策依据，不能拿它代替 search_policy。
    """
    from gba_policy.chat.presentation import historical_runtime

    start = time.monotonic()

    # 统一包装返回格式（文本内容 + SearchArtifact 埋指标、耗时）
    def _artifact(content: str, *, query: str = "", note: str | None = None,
                  evidence: str = "unknown", status: str = "succeeded") -> tuple[str, SearchArtifact]:
        return content, SearchArtifact(
            provider="previous_turn",
            query=query or "回看上一轮执行状态",
            execution_status=status,
            evidence_status=evidence,
            task_note=note,
            latency_ms=int((time.monotonic() - start) * 1000),
        )
    # 安全拿到 runtime.state，拿不到就给 None
    state = getattr(runtime, "state", None) or {}
    messages = list(state.get("messages") or [])
    # 遍历所有消息，收集所有「消息类型是 human（用户消息）」的下标，放到 `human_indexes` 里
    human_indexes = [i for i, m in enumerate(messages) if getattr(m, "type", None) == "human"]
    if not human_indexes:
        return _artifact("【上一轮执行状态】当前没有历史提问，按新问题正常处理。")

    # 最后一条 HumanMessage 就是本轮（用户刚说的“继续”），必须排除
    available = len(human_indexes) - 1
    if available <= 0:
        return _artifact("【上一轮执行状态】这是本次对话的第一个问题，没有可回看的上一轮，请按新问题正常处理。")

    # 把传入的回看轮次转成整数、限制在合法范围，算出要读取的那条用户消息下标并取出消息、截取问题文本。
    try:
        requested = int(turns_back)
    except (TypeError, ValueError):
        requested = 1
    back = min(max(requested, 1), PREV_TURN_MAX_BACK, available)
    target = human_indexes[-1 - back]
    # 用刚才算出来的下标 `target`，从消息列表 `messages` 里取出那一条目标消息对象，存到 `previous`
    previous = messages[target]
    # 取出目标用户消息，转为纯文本、去首尾空白、截断到 300 字，存为 question
    question = content_to_text(previous.content).strip()[:300]

    # 安全取出这条消息上附加字典里的presentation运行记录，取不到就是None。
    presentation = (getattr(previous, "additional_kwargs", None) or {}).get("presentation")
    status_note = ""
    if presentation:
        status = presentation.get("status")
        steps = (presentation.get("runtime") or {}).get("steps") or []
        partial = (presentation.get("text") or "").strip()
    else:
        # 旧会话没存 presentation：只能从该轮的工具消息里还原，且无法判断当时是否正常结束
        end = human_indexes[len(human_indexes) - back]  # 该轮之后的第一条 HumanMessage（即下一轮）
        runtime_record = historical_runtime(messages[target:end])
        status = None
        steps = (runtime_record or {}).get("steps") or []
        partial = ""
        status_note = "终止状态未记录（旧会话只保留了工具记录，下面可能只有调用开始、没有完成结果）"

    status_label = _STATUS_LABEL.get(status or "", status_note or "状态未记录")

    lines = [
        "【上一轮执行状态】下面是从历史记录里读到的执行情况，属于历史事实，不是本轮的检索结果，也不是政策依据。",
        f"轮次：往回第 {back} 轮" + (f"（请求第 {requested} 轮，实际最多可回看 {available} 轮）" if requested != back else ""),
        f"问题：{question}",
        f"状态：{status_label}",
    ]

    tail = ""
    if partial:
        shown, tail = _clip_answer_text(partial)
        lines.append(f"已写到这里：\n{shown}")
        lines.append("（上面这段只是断点位置，不是依据；不能把它当成已经核实过的政策内容继续沿用。）")

    lines.append("检索记录：")
    chunk_ids: list[str] = []
    if steps:
        for index, step in enumerate(steps, 1):
            sources = step.get("sources") or []
            lines.append(f"  {index}) query={step.get('query') or '（未记录）'}（命中 {len(sources)} 块，证据状态：{step.get('evidence') or '未知'}）")
            if not sources:
                lines.append("     没有可用来源")
            for source in sources:
                chunk_id = source.get("chunk_id") or ""
                label = " | ".join(str(part) for part in [
                    chunk_id or "（无块ID）",
                    f"标题：{source.get('title') or '未知政策'}",
                    source.get("city") or "",
                    source.get("section_title") or "",
                ] if part)
                lines.append(f"     - {label}")
                if chunk_id and chunk_id not in chunk_ids:
                    chunk_ids.append(chunk_id)
    else:
        lines.append("  没有记录到检索动作；可能是还没开始检索就被中断，或该轮没有调用工具。")

    lines += [
        f"可回看轮数：{available} 轮",
        "【怎么用】",
        "1. 这里没有政策正文。需要核对某块的完整条件、金额或期限时，按上面的块ID调用 read_policy_chunk；不要自己编ID，也不要改一位数字再试。",
        "2. 先看检索词和标题对不对得上。方向不对（例如问内地青年去香港工作，命中的却是香港青年到内地就业的计划）就直接用 search_policy 重新检索，不要顺着旧块续写。",
        "3. 上一轮那句没写完的话只表示断点位置，不是依据。",
        "4. 本工具不提供政策依据；没有可用的政策正文时，仍要走 read_policy_chunk 或 search_policy。",
    ]

    note = None
    if question:
        note = f"用户上一轮的问题是「{question}」；该轮{status_label}。"
        if tail:
            note += f"需要接着这一段往下写：…{tail[-200:]}"

    return _artifact("\n".join(lines), query=question[:100], note=note)


@tool(response_format="content_and_artifact")
async def read_policy_chunk(chunk_ids: list[str]) -> tuple[str, SearchArtifact]:
    """按政策块ID读取原文全文（ID 形如 gz_xxx_2025_009_0）。

    块ID 只能取自 get_previous_turn_state 的返回，或检索结果里【块ID：…】一项，不要自行推断或拼造。
    需要核对某条政策原文的完整条件、金额、期限，或上一轮的片段不够用时使用。整块返回，不截断。
    查不到只说明当前索引里没有这个块，请改用 search_policy 按主题检索，不要重复试同一批ID。
    """
    from gba_policy.services.rag import read_chunks_by_id

    start = time.monotonic()

    # 这个_artifact函数组装返回内容和SearchArtifact指标对象，带上来源、证据状态、耗时等埋点信息。
    def _artifact(content: str, *, sources: list[PolicySource] | None = None,
                  evidence: str = "empty", status: str = "succeeded",
                  error_code: str | None = None) -> tuple[str, SearchArtifact]:
        return content, SearchArtifact(
            provider="qdrant_by_id",
            query=f"读取 {len(seen)} 个政策原文块" if seen else "读取政策原文块",
            execution_status=status,
            evidence_status=evidence,
            sources=sources or [],
            error_code=error_code,
            latency_ms=int((time.monotonic() - start) * 1000),
        )

    # 遍历传入的chunk_ids，清洗、去重得到有效ID列表seen，若无有效ID就返回提示。
    seen: list[str] = []
    for raw in chunk_ids or []:
        chunk_id = str(raw or "").strip()
        if chunk_id and chunk_id not in seen:
            seen.append(chunk_id)

    if not seen:
        return _artifact("没有给出块ID。请先从 get_previous_turn_state 或检索结果里取到ID再读取；"
                         "不知道ID时直接用 search_policy 按主题检索。")

    # `seen[:N]` → 从开头取到下标 N 之前（前 N 个元素）
    # `seen[N:]` → 从下标 N 一直取到末尾（剩下的元素）
    requested = seen[:CHUNK_BATCH_LIMIT]
    skipped = seen[CHUNK_BATCH_LIMIT:]


    # 异步在线程里调用读取块函数，捕获异常就返回失败提示，无异常则初始化输出行、来源列表和缺失ID列表。
    try:
        payloads = await asyncio.to_thread(read_chunks_by_id, requested)
    except Exception as exc:
        return _artifact(f"按ID回读失败（{type(exc).__name__}）。请改用 search_policy 按主题检索，"
                         f"并向用户说明本次无法核对原文。", status="failed", error_code=type(exc).__name__)

    lines = ["【按ID读取的政策原文】以下是当前索引中的入库规范文本，可能与官方页面在繁简字形上不同；"
             "官方标题与链接见每块开头。"]
    sources: list[PolicySource] = []
    missing: list[str] = []

    # 遍历本次要读取的块ID，index从1开始计数
    for index, chunk_id in enumerate(requested, 1):
        # 根据块ID拿到读取出来的政策payload
        payload = payloads.get(chunk_id)
        # 拿不到这个块的数据，加入缺失列表，跳过后续处理
        if not payload:
            missing.append(chunk_id)
            continue
        # 把payload转换成规范的PolicySource来源对象
        source = _payload_source(payload)
        # 存入来源列表，用于埋点artifact
        sources.append(source)
        # 判断这条政策状态是否为【现行】
        current = (payload.get("status") or "") == "现行"
        # 拼接政策基础信息行，追加到输出文本数组lines
        lines.append(f"[{index}] 标题：{payload.get('title') or '未知政策'} | 城市：{payload.get('city') or '未标注'}"
                     f" | 章节：{payload.get('section_title') or '未标注'} | 文号：{payload.get('policy_no') or '未标注'}"
                     f" | 状态：{payload.get('status') or '未标注'}"
                     f" | 期限：{payload.get('effective_from') or '原文未明确'}至{payload.get('effective_to') or '原文未明确'}"
                     f" | 核验日期：{payload.get('verified_at') or '未标注'}"
                     f" | 资料类型：{payload.get('document_type') or '未标注'}")
        # 如果有适用范围备注，追加适用提醒
        if payload.get("scope_note"):
            lines.append(f"     适用提醒：{payload.get('scope_note')}")
        # 打印块ID
        lines.append(f"     块ID：{chunk_id}")
        # 如果存在官方链接，追加链接
        if payload.get("source_url"):
            lines.append(f"     官方链接：{payload.get('source_url')}")
        # 政策不是现行的，增加风险提示
        if not current:
            lines.append(f"     注意：该块当前状态为“{payload.get('status') or '未标注'}”，不能作为现行政策依据，"
                         f"回答时须提示用户核对现行版本。")
        # 追加政策正文文本
        lines.append(str(payload.get("text") or "").strip())
        # 空一行做分隔
        lines.append("")

    # 如果存在读取失败、找不到的块ID，追加缺失说明
    if missing:
        lines.append(f"【未读到的块ID】{len(missing)} 个：{'、'.join(missing)}")
        lines.append("当前索引里没有这些块。可能是资料被重新切分或重建过；这不代表该政策不存在，"
                     "请改用 search_policy 按主题检索，不要重复试同一批ID，也不要修改ID的序号再猜。")
    # 还有一批ID超过批量上限没读，追加待读提示
    if skipped:
        lines.append(f"【本次未读取】超过单次上限 {CHUNK_BATCH_LIMIT} 个，以下ID留到下一次：{'、'.join(skipped)}")
    # 来源为空并且没有其他内容，兜底提示无原文
    if not sources and not lines[1:]:
        lines.append("没有读到任何原文块。")

    # 把所有文本换行拼接，调用_artifact包装内容+埋点指标返回
    return _artifact("\n".join(lines), sources=sources,
                     evidence="found" if sources else "empty")
