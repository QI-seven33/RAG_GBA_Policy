from typing import TypedDict, Annotated
from langchain_core.messages import BaseMessage
from langgraph.graph import add_messages


class OverAllState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    status: str
    retry_count: int  # 重试次数
    # 2026-11-17 清理：原有 last_tool_result（上一轮工具返回的原始内容）与
    # compacted_messages（被压缩消息的归档区）两个字段，全项目仅在此处声明，
    # 运行代码、测试与评测均无读写，属于残留定义，故移除。
