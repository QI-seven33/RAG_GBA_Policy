from langchain.agents import create_agent
from gba_policy.chat.state import OverAllState
from gba_policy.chat.llm import model, sys_msg
from gba_policy.chat.model_options import select_request_model, request_model
from langchain_core.messages import ToolMessage, SystemMessage
from langchain.agents.middleware import (
    after_model,
    wrap_tool_call,
    ToolCallLimitMiddleware,
    ModelCallLimitMiddleware
)
import logging

logger = logging.getLogger(__name__)

from gba_policy.chat.compact_middleware import compact_for_model_only
from langgraph.graph import END, StateGraph, START
import asyncio
from langchain_core.messages import AIMessage, HumanMessage
from langchain.tools.tool_node import ToolCallRequest
from gba_policy.chat.tools import (
    deepseek_tools_web_search,
    search_policy,
    get_previous_turn_state,
    read_policy_chunk,
)
from langgraph.types import Command
from langgraph.errors import NodeError
from datetime import datetime
from langchain.agents.middleware import ToolRetryMiddleware, ModelRetryMiddleware
from gba_policy.config import ENABLE_WEB_SEARCH
from gba_policy.policy_scope import current_turn_messages

from gba_policy.attachments.context import read_attachment, attachments_for_model, model_messages

# 证据统计时排除的工具：read_attachment 只读附件；get_previous_turn_state 只提供历史元数据，
# 它们都不构成政策依据，算进 recent_tools 会让“只查状态就作答”被误判为已经取得证据。
EVIDENCE_EXEMPT_TOOLS = {"read_attachment", "get_previous_turn_state"}

tools = [search_policy, read_attachment, get_previous_turn_state, read_policy_chunk]
if ENABLE_WEB_SEARCH:
    tools.append(deepseek_tools_web_search)


# * 把 state["messages"] 里的元素展开到新列表 并追加 AIMessage(content="请求异常")
def finalize(state: OverAllState) -> OverAllState:
    # 检查是否是从错误分支过来的
    error_msg = state.get("status", "")
    # 如果是从 payment_error_handler 路由过来的，给个明确的提示
    if "compensated" in str(error_msg):
        content = f"服务节点异常，请稍后重试。"  # 或者更友好的提示
    else:
        content = "请求异常，请稍后重试。"

    new_messages = [*state["messages"], AIMessage(content=content)]
    return {"messages": new_messages}


def payment_error_handler(state: OverAllState, error: NodeError):
    print(f"节点 '{error.node}' 在重试后最终失败: {error.error}")
    return Command(
        update={"status": f"compensated: {error.error}"},
        goto="finalize",
    )


from langchain_core.messages import ToolMessage, HumanMessage, SystemMessage, AIMessage


def evaluate_node(state: OverAllState) -> OverAllState:
    """
    质量门禁：基于 ToolMessage.artifact 做确定性判断。
    """

    # state.get("messages", []) 安全取字段，没有就返回 []
    messages = state.get("messages", [])

    # 如果触发限额，直接返回 limit_reached，避免误判为 sufficient
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        if isinstance(msg, AIMessage):
            content = str(msg.content)
            if "Tool call limit reached" in content or "Model call limits exceeded" in content:
                return {"status": "limit_reached", "retry_count": state.get("retry_count", 0)}

    recent_tools = []
    # 从后往前遍历 messages 列表，找到最近的 ToolMessage 消息，直到遇到 HumanMessage
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        # "artifact" 在 LangChain 里，它指：工具执行时产生的、给程序看的结构化数据，和给模型看的 content 分开
        if isinstance(msg, ToolMessage) and getattr(msg, "artifact", None) and msg.name not in EVIDENCE_EXEMPT_TOOLS:  # getattr( 对象, "属性名", 默认值 )
            recent_tools.append(msg)
    # 反转术式
    recent_tools.reverse()
    # 安全取 artifact 的 evidence_status 属性，没有就 None
    artifacts = [
        getattr(tool_message.artifact, "evidence_status", None)
        for tool_message in recent_tools
    ]
    logger.debug(
        f"evaluate_node: recent_tools={len(recent_tools)}, "
        f"artifacts={artifacts}, retry_count={state.get('retry_count', 0)}"
    )

    if not recent_tools:
        # 用 state.get("retry_count", 0) 安全取值，没有就 0
        return {"status": "sufficient", "retry_count": state.get("retry_count", 0)}

    # 最新那条工具消息的 artifact
    artifact = recent_tools[-1].artifact

    if artifact.execution_status == "failed":
        return {
            "status": "insufficient",
            "retry_count": state.get("retry_count", 0),
            "messages": [SystemMessage(
                content="搜索工具执行失败。请告知用户当前无法完成搜索。"
            )],
        }

    if artifact.evidence_status == "empty":
        # 按ID回读未命中，说明索引里没有这个块，换关键词检索是唯一出路；
        # 沿用“请换一个关键词重试”会让模型继续试同一批ID。
        if recent_tools[-1].name == "read_policy_chunk":
            hint = ("按块ID没有读到原文，说明当前索引里没有这些块。"
                    "请改用 search_policy 按主题检索，不要重复试同一批ID。")
        else:
            hint = "搜索未找到结果。请换一个关键词重试。"
        return {
            "status": "insufficient",
            "retry_count": state.get("retry_count", 0),
            "messages": [SystemMessage(content=hint)],
        }

    return {"status": "sufficient", "retry_count": state.get("retry_count", 0)}


async def force_answer_node(state: OverAllState) -> OverAllState:
    """触发工具调用限额时，汇总本轮所有成功检索结果，强制生成回答。"""
    messages = state.get("messages", [])

    # 收集本轮所有成功的检索上下文（不 break，不 reversed）
    context_parts = []
    # 2026-11-16：保留下方原学习注释，但实际只汇总本轮，避免引用旧课题或旧问题的资料。
    for msg in current_turn_messages(messages):
        if isinstance(msg, ToolMessage) and getattr(msg, "artifact", None):
            if getattr(msg.artifact, "evidence_status", None) == "found":
                context_parts.append(str(msg.content))
    context_str = "\n\n".join(context_parts) if context_parts else "未检索到相关政策依据。"

    # 取最后一条 HumanMessage 作为当前问题
    user_query = ""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            user_query = msg.content
            break

    # 续答场景下最后一句可能只是“继续”，原问题和待续位置记在工具 artifact 的 task_note 里。
    # 单独作为任务说明传给兜底，不混进【政策背景材料】，避免把历史元数据当证据。
    # 遍历本轮里所有工具返回的 artifact，提取里面的`task_note`，去重、拼成一段任务备注，专门给续答兜底用；它是任务提示，不是政策证据，不能混进政策上下文
    task_notes = []
    for msg in current_turn_messages(messages):
        if not isinstance(msg, ToolMessage):
            continue
        artifact = getattr(msg, "artifact", None)
        # 旧会话还原出来的 artifact 可能是 dict，两种都要兼容
        note = artifact.get("task_note") if isinstance(artifact, dict) else getattr(artifact, "task_note", None)
        if note:
            task_notes.append(str(note))
    task_str = "\n".join(dict.fromkeys(task_notes))  # 去重且保序

    prompt = f"""系统为您分配了检索次数以达上限，请根据以下已有的【政策背景材料】回答用户的问题。如果材料不足以回答，请如实说明，不可根据训练数据回答过时的信息。
        【政策背景材料】
        {context_str}

        【用户问题】
        {user_query}
        """
    if task_str:
        prompt += f"""
        【任务状态】（来自上一轮执行记录，只用于确认要回答什么、写到哪里，不是政策依据）
        {task_str}
        """

    selected_model = request_model()
    try:
        if any(m.type == "human" and m.additional_kwargs.get("attachments") for m in messages):
            response = await selected_model.ainvoke([sys_msg, *await model_messages(messages),
                HumanMessage(content="工具调用次数已达上限，请依据已经读取的附件和检索结果回答；没有读取的内容请如实说明。")])
        else:
            response = await selected_model.ainvoke([sys_msg, HumanMessage(content=prompt)])
        answer_text = response.content if hasattr(response, "content") else str(response)
    except Exception as e:
        logger.error(f"force_answer_node 模型调用失败: {e}")
        answer_text = "已为您检索到相关政策，但生成回答时遇到问题，请参考下方来源原文。"

    return {"messages": [AIMessage(content=answer_text)], "status": "sufficient"}


# 是重试计数器节点
def increment_node(state):
    return {"retry_count": state.get("retry_count", 0) + 1}


def route_after_evaluate(state):
    if state.get("status") == "limit_reached":
        return "force_answer_node"
    if state.get("retry_count", 0) >= 2:
        return "__end__"
    if state.get("status") == "insufficient":
        # 跳转到重试计数器节点
        return "increment_node"
    return "__end__"


# @after_model 是 LangChain 的中间件装饰器，把函数注册成"模型调用之后"执行的钩子函数
@after_model
def inject_timestamp(state, runtime):
    """给最新 AIMessage 注入时间戳，并继承本轮回复的版本元数据。"""
    messages = state.get("messages", [])
    if messages:
        last = messages[-1]
        if isinstance(last, AIMessage):
            # last.additional_kwargs AIMessage 的附加字段字典
            if not last.additional_kwargs.get("ts"):
                last.additional_kwargs["ts"] = datetime.now().isoformat()  # .isoformat()	转 ISO 8601 字符串
            for message in reversed(messages[:-1]):
                if not isinstance(message, HumanMessage):
                    # continue 是 Python 循环里的控制流关键字，作用是跳过本次循环剩下的代码，直接进入下一次循环
                    continue
                reply_group_id = message.additional_kwargs.get(
                    "reply_version_group_id")  # 从字典里取 reply_version_group_id 这个键的值
                if reply_group_id:
                    last.additional_kwargs["version_group_id"] = reply_group_id
                    last.additional_kwargs["version_num"] = int(
                        message.additional_kwargs.get("reply_version_num", 0)
                    )
                break
    return None


@wrap_tool_call
async def tool_timeout_middleware(request: ToolCallRequest, handler):
    """给工具调用加硬超时，超时后抛 TimeoutError 触发后续重试"""
    try:
        # wait_for 是 asyncio 的超时包装器
        # 它等待 coro 完成，但最多等 timeout 秒 , 如果超时，抛出 asyncio.TimeoutError 异常
        # 如果完成，返回协程或 Future 的结果
        return await asyncio.wait_for(
            handler(request),
            timeout=120.0 if request.tool_call["name"] == "read_attachment" else 60.0
        )
    except asyncio.TimeoutError:
        raise TimeoutError(
            f"工具 '{request.tool_call['name']}' 执行超过 60 秒"
        )


agent = create_agent(
    model=model,
    tools=tools,
    system_prompt=sys_msg,
    middleware=[
        tool_timeout_middleware,
        # 工具重试器
        ToolRetryMiddleware(
            max_retries=3,
            on_failure="error",
            tools=[tool.name for tool in tools],
            retry_on=(TimeoutError, ConnectionError),
        ),
        # 模型重试器
        ModelRetryMiddleware(
            max_retries=3,
            backoff_factor=2.0,
            initial_delay=1.0,
        ),
        # 工具调用限制器
        ToolCallLimitMiddleware(
            run_limit=15,
            exit_behavior="end"
        ),
        # 模型调用限制器
        ModelCallLimitMiddleware(
            run_limit=8,
            exit_behavior="end"
        ),
        select_request_model,
        compact_for_model_only,
        attachments_for_model,
        inject_timestamp,
    ]
)


def build_raw_graph():
    builder = StateGraph(state_schema=OverAllState)
    builder.add_node(
        "agent_node",
        agent,
        error_handler=payment_error_handler,
    )
    builder.add_node("finalize", finalize)
    builder.add_node("evaluate_node", evaluate_node)
    builder.add_node("increment_node", increment_node)
    builder.add_node("force_answer_node", force_answer_node)

    builder.add_edge(START, "agent_node")
    builder.add_edge("agent_node", "evaluate_node")
    builder.add_conditional_edges(
        "evaluate_node",
        route_after_evaluate,
        {
            "force_answer_node": "force_answer_node",
            "increment_node": "increment_node",
            "__end__": END,
        }
    )
    builder.add_edge("increment_node", "agent_node")
    builder.add_edge("finalize", END)
    builder.add_edge("force_answer_node", END)

    return builder
