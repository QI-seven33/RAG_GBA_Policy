# service.py
import re
import asyncio
import time
import psycopg
from uuid import uuid4
from gba_policy.chat.graph import build_raw_graph
from gba_policy.chat.tool_results import SearchArtifact
from gba_policy.chat.model_options import set_options, reset_options, context_usage
from gba_policy.chat.presentation import (
    new_runtime, tool_started, tool_finished, finish_runtime, snapshot,
    runtime_sources, historical_runtime, add_reasoning, finish_reasoning, stored_runtime,
)
from gba_policy.db.pg_store import close_pg_store, get_postgres_checkpointer
from langchain_core.messages import AIMessage, HumanMessage
from gba_policy.chat.exceptions import CustomExceptionCode
from datetime import datetime
from api_exception import APIException
import logging
from gba_policy.chat.compact_middleware import set_db_connection
from gba_policy.chat.message_utils import content_to_text

# 模块级 logger，用模块名 service 做 logger 名
logger = logging.getLogger(__name__)

# 活跃的流式对话任务注册表，供 /api/chat/stop 取消
# 它是个"注册表"：谁在跑流式对话，就把自己的任务登记进来；跑完就注销登记
_active_tasks: dict[str, asyncio.Task] = {}

# 写进 checkpoint 的思考过程上限。思考内容只用于展示，不参与回答，
# 但长会话里每轮几千字会把历史撑大，所以落盘时截断；流式期间仍完整发送。
REASONING_STORE_LIMIT = 6000

# 全局单例，存储 LangGraph 编译后的执行图和 PostgreSQL 连接池
# 在 FastAPI lifespan 的 startup 阶段初始化，shutdown 阶段清理
graph = None
db_connection = None
checkpointer = None


async def init_agent_service():
    """服务启动钩子：初始化 graph 和 PostgreSQL。"""
    global graph, db_connection, checkpointer
    # await 等待协程执行完，拿到返回值
    checkpointer, connection = await get_postgres_checkpointer()  # 调用 pg_store.py 获取检查点和业务连接池
    db_connection = connection  # 存到模块级变量 db_connection 中
    # 把数据库连接从 service 层注入到 compact_middleware 层，方便中间件使用数据库
    # 启动时调一次，把数据库连接塞进全局变量
    set_db_connection(connection)  # 调用 compact_middleware.py 中的 set_db_connection 函数
    from gba_policy.attachments.store import init_attachments
    await init_attachments(connection)
    builder = build_raw_graph()
    graph = builder.compile(checkpointer=checkpointer)  # 给 LangGraph 用，编译执行图
    print("Agent服务初始化完成")


async def _ensure_graph():
    """
    防御性检查：确保 graph 已初始化。
    FastAPI lifespan 已保证 init_agent_service() 在请求到达前执行完毕，
    此函数主要防止编码错误或未来架构变更导致的未初始化访问。
    """
    global graph
    if graph is None:
        raise RuntimeError("Agent graph未完成初始化，请检查FastAPI lifespan启动流程")
    return graph


async def shutdown_agent_service():
    """服务关闭钩子：释放 PostgreSQL 连接。"""
    global graph, db_connection, checkpointer
    if db_connection is not None:
        await close_pg_store()  # 关闭 PostgreSQL 连接
        graph = None
        db_connection = None
        checkpointer = None
        set_db_connection(None)
        print("PostgreSQL连接已关闭")


# ─────────────────────────────────────────────────────────────
# 工作区
# ─────────────────────────────────────────────────────────────


async def get_workspace(workspace_id: str) -> dict:
    """ID 作为条件，查该工作区的完整信息"""
    # 进入时：调 __aenter__，返回的值赋给 cursor
    # 块结束时：调 __aexit__，自动关闭游标
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT workspace_id, name, mode, created_at
                FROM workspaces
                WHERE workspace_id = %s
                """,
                (workspace_id,),  # 加上逗号 表示 (workspace_id,) 是单元素元组
            )
            # 连接池使用 dict_row，查询结果可以按列名读取。
            row = await cursor.fetchone()  # cursor.fetchone()：取一行结果
        if not row:
            raise APIException(
                error_code=CustomExceptionCode.WORKSPACE_NOT_FOUND,
                http_status_code=404,
            )
        return dict(row)


# 默认值 None，表示"不传就不过滤
# 只保留 chat 工作区；未实现的 work 模式已逐字归档。
async def list_workspaces(mode: str | None = None) -> list[dict]:
    async with db_connection.connection() as connection:
        if mode is not None and mode != "chat":
            raise APIException(
                error_code=CustomExceptionCode.WORKSPACE_INVALID,
                http_status_code=400,
            )
        # 没有 WHERE，查所有工作区
        # params = () 空元组  因为没有 ? 占位符，参数为空
        if mode is None:
            query = """
                    SELECT workspace_id, name, mode, created_at
                    FROM workspaces
                    ORDER BY created_at, name \
                    """
            params = ()
        else:
            # 按 mode 过滤
            query = """
                    SELECT workspace_id, name, mode, created_at
                    FROM workspaces
                    WHERE mode = %s
                    ORDER BY created_at, name \
                    """
            params = (mode,)
        async with connection.cursor() as cursor:
            await cursor.execute(query, params)
            # fetchone返回 一行（Row 或 None）
            # fetchall返回 所有行（列表，每个元素是 Row 对象）
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]


# ─────────────────────────────────────────────────────────────
# 主会话元数据：active_leaf_thread_id 读写
# ─────────────────────────────────────────────────────────────

async def _get_active_leaf_thread(main_thread_id: str) -> str:
    """
    读主会话当前活跃的 leaf thread_id。
    没有记录或为 NULL 时，返回主 thread 自己。
    """
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT active_leaf_thread_id FROM threads WHERE thread_id = %s",
                (main_thread_id,),
            )
            row = await cursor.fetchone()  # cursor.fetchone()：取一行结果
        if row and row["active_leaf_thread_id"]:
            return row["active_leaf_thread_id"]
        return main_thread_id


async def _set_active_leaf_thread(main_thread_id: str, leaf_thread_id: str) -> None:
    """更新主会话的 active_leaf_thread_id。"""
    async with db_connection.connection() as connection:
        await connection.execute(
            """
            UPDATE threads
            SET active_leaf_thread_id = %s,
                updated_at            = CURRENT_TIMESTAMP
            WHERE thread_id = %s
            """,
            (leaf_thread_id, main_thread_id),
        )
        await connection.commit()


# ─────────────────────────────────────────────────────────────
# 内容与时间归一化
# ─────────────────────────────────────────────────────────────

# def _content_to_text(content) -> str:
#     """
#     把 LangChain 1.x 的 content 归一化成纯字符串。
#     content 可能是：
#       - str：旧格式，直接用
#       - list[dict]：新格式，如 [{"type": "text", "text": "...", "index": 0}]
#     """
#     if isinstance(content, str):
#         return content
#     if isinstance(content, list):
#         parts = []
#         for block in content:
#             if isinstance(block, str):
#                 parts.append(block)
#             elif isinstance(block, dict):
#                 if block.get("type") == "text" and "text" in block:
#                     parts.append(block["text"])
#         return "".join(parts)
#     return str(content) if content else ""


def _to_millis(ts):
    if isinstance(ts, datetime):
        return int(ts.timestamp() * 1000)
    """把 ISO 字符串或数字时间戳统一转成毫秒时间戳。"""
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        # 根据数字大小，判断它是"秒"还是"毫秒"，统一转成毫秒
        # 1e12 是科学计数法 1e12 == 1000000000000    # 1 后面 12 个 0，共 13 位
        return int(ts * 1000) if ts < 1e12 else int(ts)
    if isinstance(ts, str):
        try:
            # str.replace(old, new) 语法 把字符串里所有 old 替换成 new
            # 这里把 "Z" 替换成 "+00:00"，因为 ISO 时间戳里 "Z" 表示 UTC 时间 "2026-09-17T14:30:00Z"
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return int(dt.timestamp() * 1000)
        except Exception:
            return None
    return None


def _msg_id(msg) -> str | None:
    """取 LangChain message 的物理 ID；读取时绝不临时生成 ID。"""
    # getattr(对象, "属性名", 默认值)：安全取属性
    # 安全取 msg.id 属性；没有就返回 None
    mid = getattr(msg, "id", None)
    return str(mid) if mid else None


def _version_group_id(msg) -> str | None:
    """取跨 thread 稳定的版本组 ID，兼容尚无元数据的旧消息。"""
    # msg.additional_kwargs：消息的附加字段字典
    # .get("version_group_id")：取该字段，没有返回 None
    group_id = msg.additional_kwargs.get("version_group_id")
    # 如果没有 version_group_id 字段，返回消息的物理 ID
    return str(group_id) if group_id else _msg_id(msg)


def _version_num(msg) -> int:
    """取消息在版本组中的编号；旧消息视为原版 0。"""
    value = msg.additional_kwargs.get("version_num", 0)
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


# ─────────────────────────────────────────────────────────────
# 扁平化消息（用 LangChain msg.id 做稳定 ID）
# ─────────────────────────────────────────────────────────────

def _artifact_evidence(artifact) -> tuple[list[dict], str | None]:
    """
    从工具消息的 artifact 里取出检索来源和证据状态。

    checkpoint 读回来的是 dict（LangGraph 反序列化后的形态），运行时是
    SearchArtifact 对象，两种都要认。返回的 sources 是可直接喂给前端的字典。
    """
    if artifact is None:
        return [], None

    if isinstance(artifact, dict):
        raw_sources = artifact.get("sources") or []
        evidence = artifact.get("evidence_status")
    else:
        raw_sources = [
            src.model_dump(mode="json")
            for src in (getattr(artifact, "sources", None) or [])
            if hasattr(src, "model_dump")
        ]
        evidence = getattr(artifact, "evidence_status", None)

    sources = [
        src for src in raw_sources
        if isinstance(src, dict) and (src.get("url") or src.get("chunk_id"))
    ]
    if evidence not in ("found", "empty"):
        evidence = None
    return sources, evidence


def _source_key(source: dict) -> tuple:
    return (
        source.get("chunk_id") or "",
        source.get("url") or "",
        source.get("section_title") or "",
    )


def _flatten_messages(raw_messages: list) -> list[dict]:
    """
    把 LangGraph 的原始消息数组扁平化成前端可用的消息列表。
    只保留 human 和「有 content 的 ai」两类，跳过纯工具消息——但工具消息里的
    artifact 会挂到本轮最后一条 AI 上，否则刷新会话后政策依据就丢了。
    """
    all_messages: list[dict] = []
    turn: list[dict] = []  # 当前这一问的消息
    turn_sources: list[dict] = []  # 本轮检索到的来源（按 chunk/url 去重）
    turn_evidence: str | None = None
    seen: set[tuple] = set()
    turn_raw: list = []
    presentation: dict = {}

    def flush_turn() -> None:
        nonlocal turn, turn_sources, turn_evidence, seen, turn_raw, presentation
        if not turn:
            return
        runtime = presentation.get("runtime") or historical_runtime(turn_raw)
        answers = [m for m in turn if m["role"] == "assistant"]
        if runtime and not answers:
            human = next((message for message in turn_raw if message.type == "human"), None)
            answer = {"messageId": None,
                      "versionGroupId": human.additional_kwargs.get("reply_version_group_id") if human else None,
                      "versionNum": int(human.additional_kwargs.get("reply_version_num", 0)) if human else 0,
                      "role": "assistant", "text": "", "createdAt": turn[0].get("createdAt")}
            turn.append(answer)
            answers.append(answer)
        if answers:
            answer = answers[-1]
            if presentation:
                # 以用户实际看到的正文为准，中止后不补出尚未显示的内容。
                answer["text"] = presentation.get("text", answer["text"])
                answer["phase"] = presentation.get("status", "done")
                answer["sourcesVisible"] = presentation.get("sourcesVisible", True)
                if answer["phase"] == "error":
                    answer["error"] = "这一轮没有完成，请稍后再试"
                turn_sources = runtime_sources(runtime) if runtime else turn_sources
            if runtime:
                if "answerStart" not in runtime and answer["text"] == "".join(
                        content_to_text(m.content) for m in turn_raw if m.type == "ai"):
                    recovered = historical_runtime(turn_raw)
                    if recovered:
                        runtime = {**runtime, "answerStart": recovered["answerStart"]}
                answer["runtime"] = runtime
            if turn_sources and answer.get("sourcesVisible", True):
                answer["sources"] = turn_sources
                answer["evidenceStatus"] = turn_evidence or "found"
            elif turn_evidence and answer.get("sourcesVisible", True):
                answer["evidenceStatus"] = turn_evidence
        all_messages.extend(turn)
        turn, turn_sources, turn_evidence, seen, turn_raw, presentation = [], [], None, set(), [], {}

    for msg in raw_messages:
        if msg.type == "human":
            flush_turn()
            turn_raw.append(msg)
            presentation = msg.additional_kwargs.get("presentation") or {}
            turn.append({
                "messageId": _msg_id(msg),
                "versionGroupId": _version_group_id(msg),
                "versionNum": _version_num(msg),
                "role": "user",
                "text": content_to_text(msg.content),
                "attachments": msg.additional_kwargs.get("attachments", []),
                "createdAt": _to_millis(msg.additional_kwargs.get("ts")),
            })
        elif msg.type == "tool":
            turn_raw.append(msg)
            found, evidence = _artifact_evidence(getattr(msg, "artifact", None))
            for source in found:
                key = _source_key(source)
                if key in seen:
                    continue
                seen.add(key)
                turn_sources.append(source)
            if evidence == "found" or (evidence and turn_evidence is None):
                turn_evidence = evidence
        elif msg.type == "ai":
            turn_raw.append(msg)
            text = content_to_text(msg.content)  # 调用 message_utils.py 的 content_to_text 提取文本内容
            if not text:
                continue
            # 一轮里模型可能先说一句「我去检索」，再给出正式回答。前端把流式片段
            # 拼成一段气泡，这里也合并成同一条，否则刷新后消息条数对不上、物理 ID
            # 也贴不回来（重新生成就点不了）。ID 取最后一段，分叉锚点才是对的。
            if turn and turn[-1]["role"] == "assistant":
                merged = turn[-1]
                merged["text"] = f"{merged['text']}{text}"
                merged["messageId"] = _msg_id(msg)
                merged["versionGroupId"] = _version_group_id(msg)
                merged["versionNum"] = _version_num(msg)
                merged["createdAt"] = _to_millis(msg.additional_kwargs.get("ts")) or merged["createdAt"]
            else:
                turn.append({
                    "messageId": _msg_id(msg),
                    "versionGroupId": _version_group_id(msg),
                    "versionNum": _version_num(msg),
                    "role": "assistant",
                    "text": text,
                    "createdAt": _to_millis(msg.additional_kwargs.get("ts")),
                })

    flush_turn()
    return all_messages


async def _read_thread_messages(thread_id: str) -> list:
    """读指定 thread 的原始 LangChain messages。"""
    graph_instance = await _ensure_graph()
    config = {"configurable": {"thread_id": thread_id}}
    state = await graph_instance.aget_state(config)
    if not state or not state.values:
        return []
    return state.values.get("messages", [])


async def get_messages_from_thread(thread_id: str) -> list[dict]:
    """读取指定 thread 的全部扁平化消息（不分页）。"""
    raw = await _read_thread_messages(thread_id)
    return _flatten_messages(raw)


# ─────────────────────────────────────────────────────────────
# 消息定位辅助：按 message_id 找下标 / 找前一条 human
# ─────────────────────────────────────────────────────────────

def _find_index_by_message_id(messages: list, message_id: str) -> int:
    """在原始 messages 里按 msg.id 找下标，找不到返回 -1。"""
    # enumerate 是 Python 内置函数，作用是遍历列表时同时拿到"下标"和"元素
    for i, m in enumerate(messages):
        # _msg_id() 是 message_utils.py 中的函数，作用是取 LangChain message 的物理 ID；读取时绝不临时生成 ID
        mid = _msg_id(m)
        # 对比当前消息的物理 ID 是否等于目标 ID
        # 如果相等，返回当前索引(下标)
        if mid and mid == message_id:
            return i
    return -1


def _find_previous_human_index(messages: list, start: int) -> int:
    """从 start（含）往前找最近一条 human 消息的索引，找不到返回 -1。"""
    for i in range(start, -1, -1):
        if messages[i].type == "human":
            return i
    return -1


def _truncate_before_index(messages: list, cut_index: int) -> list:
    """
    返回一个截断后的消息列表，保留 messages[:cut_index]。
    做「边界对齐」：如果末尾是孤立的 ToolMessage（前面没有对应 tool_calls），去掉。
    """
    if cut_index <= 0:
        return []
    truncated = list(messages[:cut_index])
    while truncated and truncated[-1].type == "tool":
        truncated.pop()
    return truncated


# ─────────────────────────────────────────────────────────────
# 版本分支：创建 / 读取 / 切换
# ─────────────────────────────────────────────────────────────

async def _next_branch_num(thread_id: str, version_group_id: str) -> int:
    """取该版本组已用过的最大 branch_num + 1。"""
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT COALESCE(MAX(branch_num), 0) AS mx
                FROM message_versions
                WHERE thread_id = %s
                  AND version_group_id = %s
                """,
                (thread_id, version_group_id),
            )
            row = await cursor.fetchone()
        return (row["mx"] if row and row["mx"] else 0) + 1


async def _ensure_base_version(
        thread_id: str,
        version_group_id: str,
        source_leaf_thread_id: str,
) -> None:
    """首次分叉某个消息位置时，登记它当前所在 leaf 为原版 0。"""
    async with db_connection.connection() as connection:
        await connection.execute(
            """
            INSERT INTO message_versions
                (thread_id, version_group_id, branch_num, hidden_thread_id, kind)
            VALUES (%s, %s, 0, %s, 'root') ON CONFLICT (thread_id, version_group_id, branch_num) DO NOTHING
            """,
            (thread_id, version_group_id, source_leaf_thread_id),
        )
        await connection.commit()


async def _allocate_branch_num_with_retry(
        thread_id: str,
        version_group_id: str,
        hidden_thread_id_factory,
        kind: str,
        max_retries: int = 3,
) -> tuple[int, str]:
    """
    在唯一约束保护下分配 branch_num。
    冲突时重新计算，最多重试 max_retries 次。
    """
    async with db_connection.connection() as connection:
        for attempt in range(max_retries):
            branch_num = await _next_branch_num(thread_id, version_group_id)
            hidden_thread_id = hidden_thread_id_factory(branch_num)
            try:
                await connection.execute(
                    """
                    INSERT INTO message_versions
                        (thread_id, version_group_id, branch_num, hidden_thread_id, kind)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (thread_id, version_group_id, branch_num, hidden_thread_id, kind),
                )
                await connection.commit()
                return branch_num, hidden_thread_id
            except psycopg.errors.UniqueViolation:
                await connection.rollback()
                continue
        raise RuntimeError(
            f"branch_num 分配失败，重试 {max_retries} 次仍冲突: "
            f"thread={thread_id}, group={version_group_id}"
        )


async def create_version_branch(
        thread_id: str,
        target_message_id: str,
        new_content: str | None,
        kind: str,  # 'edit' | 'regenerate'
) -> dict:
    """
    从当前 active leaf thread 分叉一个新分支。

    - target_message_id 是 active leaf 中被点击消息的物理 msg.id。
    - version_group_id 来自消息元数据，跨分支保持稳定。
    - kind == 'edit': 用 new_content 替换 anchor 对应的 human 内容
    - kind == 'regenerate': 保持 human 内容不变，重新生成它后面的 AI

    返回新 leaf 以及重放本轮所需的版本元数据。
    """

    # 确保 graph 已初始化
    async with db_connection.connection() as connection:
        graph_instance = await _ensure_graph()

        # 1. 从当前 active leaf thread 读 messages
        # 调用 service.py 中的 _get_active_leaf_thread() 函数 读主会话当前活跃的 leaf thread_id。 没有记录或为 NULL 时，返回主 thread 自己
        active_leaf = await _get_active_leaf_thread(thread_id)
        # 调用 service.py 中的 _read_thread_messages() 函数 读取指定 thread 的原始 LangChain messages
        messages = await _read_thread_messages(active_leaf)
        if not messages:
            raise APIException(
                error_code=CustomExceptionCode.THREAD_NOT_FOUND,
                http_status_code=404,
            )

        # 2. 用物理消息 ID 定位本次操作目标
        # 调用 message_utils.py 中的 _find_index_by_message_id() 函数 查找指定物理消息 ID 在 messages 中的索引
        anchor_index = _find_index_by_message_id(messages, target_message_id)
        # 如果未找到目标消息会返回 -1，抛出 APIException
        if anchor_index < 0:
            raise APIException(
                error_code=CustomExceptionCode.INVALID_ARGUMENT,
                http_status_code=400,
            )

        # 3. 解析 fork 点与 query
        if kind == "edit":
            # anchor 必须是 human；fork 到该 human 之前
            # 如果目标消息不是 human 类型，抛出 APIException
            if messages[anchor_index].type != "human":
                raise APIException(
                    error_code=CustomExceptionCode.INVALID_ARGUMENT,
                    http_status_code=400,
                )
            human_index = anchor_index  # 这是上面找到的下标索引
            # 如果新内容为空或仅包含空格，抛出 APIException
            if not (new_content or "").strip() and not messages[anchor_index].additional_kwargs.get("attachments"):
                raise APIException(
                    error_code=CustomExceptionCode.INVALID_ARGUMENT,
                    http_status_code=400,
                )
            # 对新内容进行去空格处理
            query = (new_content or "").strip()
        else:
            # regenerate: anchor 是 AI；fork 到它对应的 human 之前
            # 如果目标消息不是 ai 类型，抛出 APIException
            if messages[anchor_index].type != "ai":
                raise APIException(
                    error_code=CustomExceptionCode.INVALID_ARGUMENT,
                    http_status_code=400,
                )
            # 如果未找到目标消息对应的 human 消息，抛出 APIException
            # 从 start（含）往前找最近一条 human 消息的索引，找不到返回 -1。
            human_index = _find_previous_human_index(messages, anchor_index)
            if human_index < 0:
                raise APIException(
                    error_code=CustomExceptionCode.INVALID_ARGUMENT,
                    http_status_code=400,
                )
            query = content_to_text(messages[human_index].content)  # 调用 message_utils.py 的 content_to_text 提取文本内容
        # 从 messages 中提取版本组 ID
        # 取跨 调用 _version_group_id() 函数 获取 anchor 稳定的版本组 ID，兼容尚无元数据的旧消息
        anchor_group_id = _version_group_id(messages[anchor_index])  # 锚点消息的组 ID
        human_group_id = _version_group_id(messages[human_index])  # human 消息的组
        if not anchor_group_id or not human_group_id:
            raise APIException(
                error_code=CustomExceptionCode.INVALID_ARGUMENT,
                http_status_code=400,
            )
        # 截断 messages 到 human_index 位置，包含 human_index 消息
        truncated = _truncate_before_index(messages, human_index)

        # 4. 每个消息位置都独立登记原版 0，再分配新版本号
        # 首次分叉某个消息位置时，登记它当前所在 leaf 为原版 0
        # 调用 service.py 中的 _ensure_base_version() 函数 允许sql语句插入数据
        await _ensure_base_version(thread_id, anchor_group_id, active_leaf)
        # 分配新版本号
        # 调用 service.py 中的 _next_branch_num() 函数 取该版本组已用过的最大 branch_num + 1
        branch_num = await _next_branch_num(thread_id, anchor_group_id)

        if kind == "edit":
            replay_human_group_id = anchor_group_id  # edit 改的是 human，anchor 就是那条 human，所以沿用它的组名
            replay_human_version_num = branch_num  # 这条 human 的新版本号 = 刚抢到的 branch_num
            replay_assistant_group_id = str(uuid4())  # AI 回答要重新生成，是全新的一组，生成新组名
            replay_assistant_version_num = 0  # 新组的第一个版本，从 0 开始
        else:
            replay_human_group_id = human_group_id
            replay_human_version_num = _version_num(messages[human_index])
            replay_assistant_group_id = anchor_group_id
            replay_assistant_version_num = branch_num

        def _make_hidden_tid(bn: int) -> str:
            # f-string（格式化字符串），用来拼出一个 hidden thread_id
            return f"{thread_id}_b{bn}_{uuid4().hex[:6]}"

        # 5. 先抢 branch_num（唯一约束保护并发安全）
        # 调用 service.py 中的 _allocate_branch_num_with_retry() 函数 用sql语句尝试插入message_versions表，分配 branch_num
        # 在唯一约束保护下分配 branch_num。
        # 冲突时重新计算，最多重试 max_retries 次
        branch_num, hidden_thread_id = await _allocate_branch_num_with_retry(
            thread_id=thread_id,
            version_group_id=anchor_group_id,
            hidden_thread_id_factory=_make_hidden_tid,
            kind=kind,
        )

        if kind == "edit":
            replay_human_version_num = branch_num
        else:
            replay_assistant_version_num = branch_num

        # 6. 再创建 hidden thread 的 checkpoint
        # 创建新分支的 checkpoint，失败就回滚版本表记录——保证版本表和 checkpoint 两个存储不会不一致
        # 这一步为新建的分支创建checkpoint：把截断后的历史（fork点之前）写进新thread的状态。
        # 如果失败，就删掉上一步在版本表插的记录，避免留下"版本表说有、checkpoint 没有"的孤儿，
        # 然后重新抛异常。核心是跨两个存储的手动补偿——先做易回滚的版本表，后做难回滚的 checkpoint，失败就回滚前者。
        new_config = {"configurable": {"thread_id": hidden_thread_id}}
        try:
            await graph_instance.aupdate_state(new_config, {"messages": truncated})
        except Exception:
            # checkpoint 创建失败，回滚版本表记录，避免孤立
            await connection.execute(
                """
                DELETE
                FROM message_versions
                WHERE thread_id = %s
                  AND version_group_id = %s
                  AND branch_num = %s
                """,
                (thread_id, anchor_group_id, branch_num),
            )
            await connection.commit()
            raise

        # 7. 把主会话的 active leaf 指向新分支
        # 更新主会话的 active_leaf_thread_id
        await _set_active_leaf_thread(thread_id, hidden_thread_id)

        return {
            "thread_id": hidden_thread_id,  # 新分支的 thread_id
            "branch_num": branch_num,  # 新分支的版本号
            "query": query,
            "attachments": messages[human_index].additional_kwargs.get("attachments", []),
            "version_group_id": anchor_group_id,  # 锚点版本组名
            "human_version_group_id": replay_human_group_id,  # human 侧版本组名
            "human_version_num": replay_human_version_num,  # human 侧版本号
            "assistant_version_group_id": replay_assistant_group_id,  # assistant 侧版本组名
            "assistant_version_num": replay_assistant_version_num,  # assistant 侧版本号
        }


async def get_message_versions(thread_id: str) -> dict[str, list[dict]]:
    """
    返回 { version_group_id: [版本列表] }。
    版本列表按 branch_num 数值排序（v0 是 root，v2 在 v10 前面）。
    """
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT version_group_id, branch_num, hidden_thread_id, kind
                FROM message_versions
                WHERE thread_id = %s
                ORDER BY version_group_id, branch_num
                """,
                (thread_id,),
            )
            rows = await cursor.fetchall()

        result: dict[str, list[dict]] = {}
        for r in rows:
            key = r["version_group_id"]
            if key not in result:
                result[key] = []
            result[key].append({
                "branch_num": r["branch_num"],
                "hidden_thread_id": r["hidden_thread_id"],
                "kind": r["kind"],
            })
        return result


async def switch_active_version(
        thread_id: str,
        version_group_id: str,
        branch_num: int,
) -> str:
    """
    切换当前会话的 active leaf 到指定版本，返回该版本的 hidden_thread_id。
    """

    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT hidden_thread_id
                FROM message_versions
                WHERE thread_id = %s
                  AND version_group_id = %s
                  AND branch_num = %s
                """,
                (thread_id, version_group_id, branch_num),
            )
            row = await cursor.fetchone()

        if not row:
            raise APIException(
                error_code=CustomExceptionCode.THREAD_NOT_FOUND,
                http_status_code=404,
            )

        hidden = row["hidden_thread_id"]
        await _set_active_leaf_thread(thread_id, hidden)
        return hidden


# ─────────────────────────────────────────────────────────────
# 分页历史
# ─────────────────────────────────────────────────────────────

async def get_conversation_messages_paginated(
        thread_id: str,
        limit: int = 20,
        before: int | None = None,
) -> dict:
    """获取指定会话当前 active leaf 的分页消息列表。"""
    # 找活跃叶子
    active_leaf = await _get_active_leaf_thread(thread_id)
    # 读指定 thread 的原始 LangChain messages
    raw_messages = await _read_thread_messages(active_leaf)
    if not raw_messages:
        return {
            "messages": [],
            "has_more": False,
            "next_cursor": None,
            "total": 0,
            "active_leaf_thread_id": active_leaf,
        }
    # 把 LangGraph 的原始消息数组扁平化成前端可用的消息列表。
    # 只保留 human 和「有 content 的 ai」两类，跳过纯工具调用消息
    all_messages = _flatten_messages(raw_messages)
    total = len(all_messages)
    # 首次请求，取最新一页消息
    if before is None:
        end = total
    else:
        # if before <= 0: end = 0 else: end = min(before, total)
        end = 0 if before <= 0 else min(before, total)

    start = max(0, end - limit)
    page = all_messages[start:end]
    has_more = start > 0
    # 下次前端就会把上次的 next_cursor 当作 before 传回来
    next_cursor = start if has_more else None

    return {
        "messages": page,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "total": total,
        "active_leaf_thread_id": active_leaf,
    }


async def _read_last_ai_text(graph_instance, config) -> str:
    """从图的最新状态里取最后一条有内容的 AI 消息，用于流结束后补发正文。"""
    try:
        snapshot = await graph_instance.aget_state(config)
        messages = (snapshot.values or {}).get("messages") or []
    except Exception:
        logger.exception("读取最终状态失败，无法补发正文")
        return ""

    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, AIMessage):
            text = content_to_text(message.content)
            if text.strip():
                return text
    return ""


async def _save_turn_presentation(graph_instance, config, human_input, runtime, text):
    """写入当前提问的展示元数据，不新增表，也不改原始检索结果。"""
    try:
        state = await graph_instance.aget_state(config)
        messages = (state.values or {}).get("messages", [])
        human = next((m for m in messages if m.id == human_input.id), human_input)
        saved = human.model_copy(deep=True)
        saved.additional_kwargs["presentation"] = {
            "runtime": stored_runtime(runtime, REASONING_STORE_LIMIT), "text": text, "status": runtime["status"],
            "sourcesVisible": runtime["status"] == "done",
        }
        updates = [saved]
        if runtime["status"] == "stopped" and text:
            start = next((i + 1 for i, m in enumerate(messages) if m.id == human_input.id), len(messages))
            committed = "".join(content_to_text(m.content) for m in messages[start:] if m.type == "ai")
            # 前导语可能已经入库，只追加尚未落盘的尾段，避免中止后重复前导语。
            tail = text[len(committed):] if text.startswith(committed) else ""
            if tail:
                updates.append(AIMessage(content=tail, additional_kwargs={
                    "ts": datetime.now().isoformat(),
                    "version_group_id": human_input.additional_kwargs["reply_version_group_id"],
                    "version_num": human_input.additional_kwargs["reply_version_num"],
                }))
        await graph_instance.aupdate_state(config, {"messages": updates})
    except Exception:
        logger.exception("保存运行链路与展示状态失败")


async def chat_stream(
        user_query: str,
        thread_id: str,
        workspace_id: str,
        human_version_group_id: str | None = None,
        human_version_num: int = 0,
        assistant_version_group_id: str | None = None,
        assistant_version_num: int = 0,
        attachment_ids: list[str] | None = None,
        draft_id: str | None = None,
        model_id: str = "deepseek-flash",
        thinking: str = "off",
):
    """
    流式对话。
    thread_id 现在是「当前 active leaf thread」，由 API 层决定。
    普通发送：active leaf = 主 thread 或某个 hidden thread。
    """

    from gba_policy.chat.compact_middleware import set_current_thread

    # 判断一个 thread_id 是不是 "hidden thread"，如果是，就剥掉 _b\d+_ 这段后缀，取出"主线程 ID"；否则原样返回

    # 解析主 thread：hidden thread 走 _b\d+_ 后缀
    # re.search	在字符串中任意位置搜索匹配，找到第一个就返回 Match 对象，否则返回 None
    # 整体模式 _b\d+_ 表示：下划线 → 字母 b → 至少一位数字 → 下划线
    is_hidden = "_b" in thread_id and re.search(r"_b\d+_", thread_id) is not None
    if is_hidden:
        # 示例:
        # thread_id	re.split 结果	[0] 得到
        # "main_b42_sub"	['main', 'sub']	"main"
        # "abc_b1_def_b2_ghi"	['abc', 'def', 'ghi']	"abc"
        # "job_b7_run"	['job', 'run']	"job"
        # "no_pattern_here"	['no_pattern_here']	"no_pattern_here"
        main_thread_id = re.split(r"_b\d+_", thread_id)[0]
    else:
        main_thread_id = thread_id
    # 调用 get_workspace 函数获取工作区信息 以 ID 作为条件，查该工作区的完整信息
    workspace = await get_workspace(workspace_id)
    attachments = []
    attachment_title = "附件对话"
    if attachment_ids:
        from gba_policy.attachments.store import validate_refs
        pending = await validate_refs(attachment_ids, workspace_id, main_thread_id, draft_id)
        attachment_title = pending[0]['name']

    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT workspace_id FROM threads WHERE thread_id = %s",
                (main_thread_id,),
            )
            existing_thread = await cursor.fetchone()  # 异步数据库查询取一行
        if existing_thread and existing_thread["workspace_id"] != workspace_id:
            raise APIException(
                error_code=CustomExceptionCode.WORKSPACE_INVALID,
                http_status_code=409,
                description="该会话不属于请求中的工作区。",
            )
        if is_hidden and not existing_thread:
            raise APIException(
                error_code=CustomExceptionCode.THREAD_NOT_FOUND,
                http_status_code=404,
            )

        # 设置请求上下文，供消息归档读取。
        set_current_thread(
            thread_id,
            main_thread_id,
            workspace_id,
            None,
        )

        # 登记 threads：主 thread 才写 title，hidden 只更新 updated_at
        if not is_hidden:
            result = await connection.execute(
                """
                INSERT INTO threads
                    (thread_id, workspace_id, title, updated_at)
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP) ON CONFLICT (thread_id) DO
                UPDATE SET updated_at = CURRENT_TIMESTAMP
                WHERE threads.workspace_id = EXCLUDED.workspace_id
                """,
                (thread_id, workspace_id, (user_query.strip() or attachment_title)[:30]),
            )
            if not result.rowcount:
                raise APIException(error_code=CustomExceptionCode.THREAD_NOT_FOUND, http_status_code=404)
        else:
            await connection.execute(
                "UPDATE threads SET updated_at = CURRENT_TIMESTAMP WHERE thread_id = %s",
                (main_thread_id,),
            )
        # 提交数据库事务
        await connection.commit()

    # 如果这条消息带了附件 ID，就把这些附件真正绑定到当前会话（thread_id）上，
    # 并把绑定后返回的附件完整记录赋给 attachments，随后随消息一起存进 checkpoint
    if attachment_ids:
        from gba_policy.attachments.store import bind_refs
        attachments = await bind_refs(attachment_ids, workspace_id, main_thread_id, draft_id)

    # 确保 graph 已初始化
    graph_instance = await _ensure_graph()
    # recursion_limit 是图的总步数上限，默认 25。agent 子图里每一次模型调用和
    # 每一次工具调用都算一步，而 agent 自己的限额是「10 次工具 + 8 次模型」，
    # 默认值会在中间件限额生效之前先把整轮打断（结束后只剩一句「服务节点异常」）。
    # 提到 60，让中间的 ToolCallLimit / ModelCallLimit 先触发，走到 force_answer_node。
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}
    # 这行是给 human_group_id 赋值：优先用传入的 human_version_group_id，没有就新生成一个 UUID4 字符串
    human_group_id = human_version_group_id or str(uuid4())
    # 这行是给 assistant_group_id 赋值：优先用传入的 assistant_version_group_id，没有就新生成一个 UUID4 字符串
    assistant_group_id = assistant_version_group_id or str(uuid4())
    # 构建输入数据：包含用户查询、版本组 ID、版本号、时间戳等
    # 只保存用户原文和附件引用；模型输入由 attachments_for_model 临时组装。
    input_data = {
        "messages": [
            HumanMessage(
                content=user_query,
                id=str(uuid4()),
                additional_kwargs={
                    "attachments": attachments,
                    "version_group_id": human_group_id,
                    "version_num": human_version_num,
                    "reply_version_group_id": assistant_group_id,
                    "reply_version_num": assistant_version_num,
                    "ts": datetime.now().isoformat(),
                },
            )
        ],
        "retry_count": 0,
    }

    started = time.monotonic()
    runtime = new_runtime(int(time.time() * 1000))
    runtime.update(model=model_id, thinking=thinking)
    options_token = set_options(model_id, thinking)
    accumulated_text = ""  # 累积已生成的文本
    accumulated_reasoning = ""  # 累积思考过程，仅用于展示；写入 checkpoint 时截断
    current_task = asyncio.current_task()  # 拿到当前 asyncio 任务
    if current_task:
        _active_tasks[thread_id] = current_task  # 注册到全局表（用于外部取消） 代码在最上面

    try:
        yield {"type": "runtime", "runtime": snapshot(runtime)}
        async for event in graph_instance.astream_events(
                input_data, config=config, version="v2"
        ):
            #  event 是 astream_events 逐条吐出的事件字典
            kind = event["event"]
            if kind == "on_chat_model_start" and "internal_summary" not in event.get("tags", []):
                if finish_reasoning(runtime, "error"):
                    yield {"type": "runtime", "runtime": snapshot(runtime)}
            elif kind == "on_chat_model_stream" and "internal_summary" not in event.get("tags", []):
                chunk = event["data"]["chunk"]
                # 思考模式下行首会先流 reasoning_content，正文为空；单独发一类事件，
                # 前端折进「思考过程」，不能混进正文（会污染引用与拷贝的内容）。
                reasoning = (getattr(chunk, "additional_kwargs", None) or {}).get("reasoning_content")
                if reasoning:
                    accumulated_reasoning += reasoning
                    step = add_reasoning(runtime, event["run_id"], reasoning)
                    yield {"type": "reasoning", "content": reasoning, "id": step["id"], "afterTools": step["afterTools"]}
                if chunk.content:  # chunk.content 是这片的文本。有内容才处理
                    finish_reasoning(runtime, run_id=event["run_id"])
                    if runtime["phase"] != "answering":
                        runtime["phase"] = "answering"
                        yield {"type": "runtime", "runtime": snapshot(runtime)}
                    accumulated_text += content_to_text(chunk.content)  # 累加，供中断时写回 checkpoint
                    yield {"type": "text", "content": content_to_text(chunk.content)}
            elif kind == "on_chat_model_end" and "internal_summary" not in event.get("tags", []):
                output = event["data"].get("output")
                reasoning = (getattr(output, "additional_kwargs", None) or {}).get("reasoning_content")
                if reasoning and not any(step["id"] == str(event["run_id"]) for step in runtime.get("reasoningSteps", [])):
                    accumulated_reasoning += reasoning
                    step = add_reasoning(runtime, event["run_id"], reasoning)
                    yield {"type": "reasoning", "content": reasoning, "id": step["id"], "afterTools": step["afterTools"]}
                closed_reasoning = finish_reasoning(runtime, run_id=event["run_id"])
                usage = context_usage(output, model_id)
                if usage:
                    runtime["contextUsage"] = usage
                if usage or closed_reasoning:
                    yield {"type": "runtime", "runtime": snapshot(runtime)}
            elif kind == "on_tool_start":
                runtime["answerStart"] = len(accumulated_text)
                tool_started(runtime, event["run_id"], event["name"], event["data"].get("input"))
                yield {"type": "tool_call", "name": event["name"], "status": "running"}
                yield {"type": "runtime", "runtime": snapshot(runtime)}
            elif kind == "on_tool_end":
                event_data = {"type": "tool_result", "name": event["name"], "status": "done"}

                tool_output = event["data"].get("output")
                artifact = getattr(tool_output, "artifact", None)

                if isinstance(artifact, SearchArtifact) and artifact.sources:
                    event_data["sources"] = [src.model_dump(mode="json") for src in artifact.sources]
                    event_data["evidence_status"] = artifact.evidence_status

                tool_finished(runtime, event["run_id"], event["name"], tool_output)
                yield event_data
                yield {"type": "runtime", "runtime": snapshot(runtime)}

        # 收尾补偿：本轮一个字都没流出来，但图里其实有一条写好的人话。
        # 两种情况会走到这里——agent 触发 recursion limit 后由 finalize 补了提示，
        # 或 force_answer_node 用 ainvoke 一次性生成（不是流式，没有 chunk 事件）。
        # 不补的话前端只会看到来源、没有正文。
        if not accumulated_text:
            fallback = await _read_last_ai_text(graph_instance, config)
            if fallback:
                accumulated_text = fallback
                yield {"type": "text", "content": fallback}
        finish_runtime(runtime, "done", int((time.monotonic() - started) * 1000))
        if accumulated_reasoning:
            runtime["reasoning"] = accumulated_reasoning[:REASONING_STORE_LIMIT]
        await _save_turn_presentation(graph_instance, config, input_data["messages"][0], runtime, accumulated_text)
        yield {"type": "runtime", "runtime": snapshot(runtime)}
    except (asyncio.CancelledError, GeneratorExit):
        finish_runtime(runtime, "stopped", int((time.monotonic() - started) * 1000))
        if accumulated_reasoning:
            runtime["reasoning"] = accumulated_reasoning[:REASONING_STORE_LIMIT]
        await asyncio.shield(_save_turn_presentation(
            graph_instance, config, input_data["messages"][0], runtime, accumulated_text,
        ))
        raise
    except Exception as e:
        finish_runtime(runtime, "error", int((time.monotonic() - started) * 1000))
        if accumulated_reasoning:
            runtime["reasoning"] = accumulated_reasoning[:REASONING_STORE_LIMIT]
        await _save_turn_presentation(graph_instance, config, input_data["messages"][0], runtime, accumulated_text)
        raise APIException(
            error_code=CustomExceptionCode.LLM_SERVICE_ERROR,
            http_status_code=503,
        ) from e
    finally:
        reset_options(options_token)
        _active_tasks.pop(thread_id, None)


async def chat_invoke(user_query: str, thread_id: str):
    try:
        graph_instance = await _ensure_graph()
        config = {"configurable": {"thread_id": thread_id}}
        return await graph_instance.ainvoke(
            {"messages": [("user", user_query)]}, config=config
        )
    except Exception as e:
        raise APIException(
            error_code=CustomExceptionCode.LLM_SERVICE_ERROR,
            http_status_code=503,
        ) from e


async def delete_conversation_thread(thread_id: str):
    """
    删除主会话：删主 thread、所有 hidden thread 的检查点、版本表记录、主会话元数据。
    """
    global checkpointer, db_connection
    from gba_policy.attachments.store import thread_files, cleanup_folders
    attachment_files = await thread_files(thread_id)
    async with db_connection.connection() as connection:
        try:
            # 没初始化就直接报错，避免后面 None.adelete_thread 崩
            if checkpointer is None:
                raise RuntimeError("Checkpointer 未初始化")

            # 收集所有相关 thread_id
            # 从版本表里查出这个主 thread 关联的所有 hidden 分支
            async with connection.cursor() as cursor:
                await cursor.execute(
                    "SELECT hidden_thread_id FROM message_versions WHERE thread_id = %s",
                    (thread_id,),
                )
                hidden_rows = await cursor.fetchall()  # 返回所有 hidden thread 的 ID.fetchall()返回所有剩余行

            for r in hidden_rows:
                # adelete_thread 是 LangGraph Checkpointer（检查点保存器）的一个内置异步方法
                # 根据传入的 thread_id，删除该会话在 Checkpointer 中存储的所有检查点和写入记录
                await checkpointer.adelete_thread(r["hidden_thread_id"])
            await checkpointer.adelete_thread(thread_id)

            await connection.execute(
                "DELETE FROM message_versions WHERE thread_id = %s", (thread_id,)
            )
            await connection.execute(
                "DELETE FROM threads WHERE thread_id = %s", (thread_id,)
            )
            # 提交事务，确保所有操作都生效
            await connection.commit()
            await cleanup_folders(attachment_files)
        except Exception as e:
            if "not found" in str(e).lower():
                return
            raise APIException(
                error_code=CustomExceptionCode.THREAD_DELETE_FAILED,
                http_status_code=500,
            ) from e


async def list_conversations(workspace_id: str) -> list[dict]:
    """查询指定工作区的会话，按最近活跃排序。"""
    await get_workspace(workspace_id)
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT thread_id,
                       workspace_id,
                       title,
                       created_at,
                       updated_at,
                       pinned,
                       active_leaf_thread_id
                FROM threads
                WHERE workspace_id = %s
                ORDER BY pinned DESC, updated_at DESC
                """,
                (workspace_id,),
            )
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def rename_conversation(thread_id: str, title: str) -> None:
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                UPDATE threads
                SET title      = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE thread_id = %s
                """,
                (title, thread_id),
            )  # cursor ≠ 结果本身，它是"能拿到结果 + 能读元信息 + 能继续操作"的对象
            # rowcount 必须在 async with 块内部取，因为退出块后 cursor 可能已关闭，rowcount 就取不到了（取决于驱动）
            # rowcount = 被更新的行数
            rowcount = cursor.rowcount
        await connection.commit()
        if rowcount == 0:
            raise APIException(
                error_code=CustomExceptionCode.THREAD_NOT_FOUND,
                http_status_code=404,
            )


async def set_conversation_pinned(thread_id: str, pinned: bool) -> None:
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "UPDATE threads SET pinned = %s WHERE thread_id = %s",
                (pinned, thread_id),
            )
            rowcount = cursor.rowcount
        await connection.commit()
        if rowcount == 0:
            raise APIException(
                error_code=CustomExceptionCode.THREAD_NOT_FOUND,
                http_status_code=404,
            )


async def get_conversation_message_count(thread_id: str) -> int:
    active_leaf = await _get_active_leaf_thread(thread_id)
    raw = await _read_thread_messages(active_leaf)
    return sum(
        1 for m in raw
        if m.type in ("human", "ai") and (m.type == "human" or m.content)
    )


# 搜索标题
async def search_conversations(workspace_id: str, keyword: str) -> list[dict]:
    """
    按标题模糊搜索会话。
    keyword 为空时返回全部，方便前端统一调用。
    """
    await get_workspace(workspace_id)
    async with db_connection.connection() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT thread_id,
                       workspace_id,
                       title,
                       created_at,
                       updated_at,
                       pinned,
                       active_leaf_thread_id
                FROM threads
                WHERE workspace_id = %s
                  AND title LIKE %s
                ORDER BY pinned DESC, updated_at DESC
                """,
                (workspace_id, f"%{keyword}%"),
            )
            rows = await cursor.fetchall()
        return [dict(r) for r in rows]
