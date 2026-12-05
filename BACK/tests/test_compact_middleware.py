from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from gba_policy.chat import compact_middleware as compact


def tool_group(count):
    calls = [{"name": "search_policy", "args": {"query": "政策"}, "id": f"call-{i}"} for i in range(count)]
    return [AIMessage(content="", tool_calls=calls), *[
        ToolMessage(content="政策原文", name="search_policy", tool_call_id=call["id"]) for call in calls
    ]]


async def compact_messages(monkeypatch, messages):
    summarized = []
    async def summarize(model, old):
        summarized.extend(old)
        return "历史摘要"
    monkeypatch.setattr(compact, "_should_compact", lambda _: True)
    monkeypatch.setattr(compact, "_summarize", summarize)
    monkeypatch.setattr(compact, "_db_connection", None)
    request = SimpleNamespace(messages=messages, override=lambda **kwargs: SimpleNamespace(**kwargs))
    async def handler(updated):
        return updated.messages
    sent = await compact.compact_for_model_only.awrap_model_call(request, handler)
    return sent, summarized


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_count,cut_result", [(1, 0), (2, 0), (2, 1)])
async def test_compaction_keeps_complete_tool_group(monkeypatch, tool_count, cut_result):
    old = HumanMessage(content="旧问题")
    group = tool_group(tool_count)
    tail = [HumanMessage(content="近期消息") for _ in range(20 - tool_count + cut_result)]
    messages = [old, *group, *tail]
    before = [message.model_dump() for message in messages]
    sent, summarized = await compact_messages(monkeypatch, messages)
    assert summarized == [old]
    assert sent[1:] == messages[1:]
    assert sent[1].tool_calls == group[0].tool_calls
    assert [message.tool_call_id for message in sent if message.type == "tool"] == [f"call-{i}" for i in range(tool_count)]
    assert [message.model_dump() for message in messages] == before


@pytest.mark.asyncio
async def test_safe_boundary_still_keeps_twenty_recent_messages(monkeypatch):
    messages = [HumanMessage(content=str(i)) for i in range(22)]
    sent, summarized = await compact_messages(monkeypatch, messages)
    assert summarized == messages[:2]
    assert sent[1:] == messages[2:]


@pytest.mark.asyncio
async def test_expanding_to_start_skips_empty_summary(monkeypatch):
    messages = [*tool_group(1), *[HumanMessage(content="近期消息") for _ in range(19)]]
    sent, summarized = await compact_messages(monkeypatch, messages)
    assert summarized == []
    assert sent is messages
