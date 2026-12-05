"""离线验证中止、运行记录、来源与 checkpoint 展示一致性，不连接数据库或付费 API。"""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, END, StateGraph

from gba_policy.chat import service
from gba_policy.chat.state import OverAllState
from gba_policy.chat.tool_results import SearchArtifact, PolicySource


class Cursor:
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def execute(self, *args): pass
    async def fetchone(self): return None


class Connection:
    def cursor(self): return Cursor()
    async def execute(self, *args): return SimpleNamespace(rowcount=1)
    async def commit(self): pass


class MemoryOnlyPool:
    @asynccontextmanager
    async def connection(self): yield Connection()


@pytest.fixture
def offline(monkeypatch):
    from gba_policy.api import chat as api

    async def workspace(_): return {"mode": "chat", "workspace_id": "default_chat"}
    async def authorize(thread_id, workspace_id, *, allow_new=False): return thread_id
    async def load_key(_): return "test-presentation-key"
    monkeypatch.setattr(service, "db_connection", MemoryOnlyPool())
    monkeypatch.setattr(service, "get_workspace", workspace)
    monkeypatch.setattr(service, "_active_tasks", {})
    monkeypatch.setattr(api, "authorize_thread", authorize)
    monkeypatch.setattr(api.accounts, "load_api_key", load_key)


class ReasoningFakeChatModel(FakeListChatModel):
    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        text = "先核实" if self.responses[0] == "检索前导语" else "再核对"
        for part in [text[:1], text[1:]]:
            await asyncio.sleep(.01)
            yield ChatGenerationChunk(message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": part}))
        async for chunk in super()._astream(messages, stop=stop, run_manager=run_manager, **kwargs):
            yield chunk


def graph_for(*, wait_before_body=False, preface=False, tool_wait=False, reasoning=False):
    @tool(response_format="content_and_artifact")
    async def search_policy(query: str):
        """离线政策检索。"""
        if tool_wait: await asyncio.Event().wait()
        return "测试条款", SearchArtifact(query=query, provider="qdrant", execution_status="succeeded",
            evidence_status="found", latency_ms=23,
            sources=[PolicySource(url="https://example.test/policy", title="测试政策", chunk_id="policy_1", city="广州")])
    model_class = ReasoningFakeChatModel if reasoning else FakeListChatModel
    intro_model = model_class(responses=["检索前导语"])
    answer_model = model_class(responses=["这是逐字输出的正文。"], sleep=.01)
    async def search(state):
        prefix = [await intro_model.ainvoke(state["messages"])] if preface else []
        call = {"name": "search_policy", "args": {"query": "广州人才政策"}, "id": "tool-1", "type": "tool_call"}
        result = await search_policy.ainvoke(call)
        return {"messages": [*prefix, AIMessage(content="", tool_calls=[{k:v for k,v in call.items() if k!="type"}]), result]}
    async def answer(state):
        if wait_before_body: await asyncio.Event().wait()
        return {"messages": [await answer_model.ainvoke(state["messages"])]}
    builder=StateGraph(OverAllState)
    builder.add_node("search", search); builder.add_node("answer", answer)
    builder.add_edge(START,"search"); builder.add_edge("search","answer"); builder.add_edge("answer",END)
    return builder.compile(checkpointer=InMemorySaver())


@pytest.mark.asyncio
async def test_completed_runtime_and_full_sources_survive_checkpoint(offline, monkeypatch):
    monkeypatch.setattr(service,"graph",graph_for())
    events=[e async for e in service.chat_stream("政策问题","completed","default_chat")]
    answer=(await service.get_messages_from_thread("completed"))[-1]
    assert answer["text"]=="".join(e["content"] for e in events if e["type"]=="text")
    assert answer["runtime"]["status"]=="done"
    assert answer["runtime"]["steps"][0]["query"]=="广州人才政策"
    assert answer["sources"][0]["chunk_id"]=="policy_1"
    assert answer["sourcesVisible"] is True
    assert events[-1]["runtime"]==answer["runtime"]
    assert not service._active_tasks


async def cancel_when(thread, predicate):
    ready=asyncio.Event(); events=[]
    async def consume():
        async for event in service.chat_stream("政策问题",thread,"default_chat"):
            events.append(event)
            if predicate(event,events): ready.set()
    task=asyncio.create_task(consume())
    await asyncio.wait_for(ready.wait(),timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError): await task
    return events,await service.get_messages_from_thread(thread)


@pytest.mark.asyncio
async def test_cancel_after_search_does_not_reveal_sources_or_new_text(offline, monkeypatch):
    monkeypatch.setattr(service,"graph",graph_for(wait_before_body=True))
    events,messages=await cancel_when("stop-search",lambda event,_: event["type"]=="tool_result")
    answer=messages[-1]
    assert answer["text"]==""
    assert answer["phase"]=="stopped"
    assert answer["sourcesVisible"] is False
    assert "sources" not in answer
    assert answer["runtime"]["steps"][0]["sources"][0]["chunk_id"]=="policy_1"
    assert answer["runtime"]["status"]=="stopped"
    assert not service._active_tasks


@pytest.mark.asyncio
async def test_cancel_during_tool_retains_incomplete_runtime_only(offline, monkeypatch):
    monkeypatch.setattr(service,"graph",graph_for(tool_wait=True))
    _,messages=await cancel_when("stop-tool",lambda event,_: event["type"]=="tool_call")
    answer=messages[-1]
    assert answer["text"]==""
    assert answer["runtime"]["steps"][0]["status"]=="stopped"
    assert not answer.get("sources")


@pytest.mark.asyncio
async def test_cancel_partial_reply_does_not_duplicate_committed_preface(offline, monkeypatch):
    monkeypatch.setattr(service,"graph",graph_for(preface=True))
    def ready(event,events):
        return event["type"]=="text" and len("".join(e["content"] for e in events if e["type"]=="text"))>len("检索前导语")
    events,messages=await cancel_when("stop-body",ready)
    shown="".join(e["content"] for e in events if e["type"]=="text")
    answer=messages[-1]
    assert answer["text"]==shown
    assert answer["text"].count("检索前导语")==1
    raw=await service._read_thread_messages("stop-body")
    assert "".join(m.content for m in raw if m.type=="ai")==shown
    assert answer["sourcesVisible"] is False


@pytest.mark.asyncio
async def test_api_disconnect_closes_stream_and_saves_runtime(offline, monkeypatch):
    from gba_policy.api import chat as api
    async def leaf(thread): return thread
    class Request:
        async def is_disconnected(self): return True
    monkeypatch.setattr(service,"graph",graph_for())
    monkeypatch.setattr(api,"_get_active_leaf_thread",leaf)
    response=await api.chat_sse(api.ChatRequest(thread_id="disconnect",query="问题"),Request(),{"workspace_id":"default_chat"})
    frames=[frame async for frame in response.body_iterator]
    assert "event: done" in frames[-1]
    assert not service._active_tasks
    answer=(await service.get_messages_from_thread("disconnect"))[-1]
    assert answer["runtime"]["status"]=="stopped"
    assert answer["text"]==""


def test_legacy_history_can_reconstruct_runtime_without_fabricated_duration():
    tool_message=ToolMessage(content="条款",tool_call_id="old-tool",name="search_policy",artifact={
        "query":"广州", "execution_status":"succeeded", "evidence_status":"found", "latency_ms":40,
        "sources":[{"url":"https://example.test/policy","title":"旧政策"}],
    })
    messages=service._flatten_messages([HumanMessage(content="问题",id="old-human"),tool_message,AIMessage(content="回答",id="old-ai")])
    assert messages[-1]["runtime"]["steps"][0]["query"]=="广州"
    assert messages[-1]["runtime"]["elapsedMs"] is None
    assert messages[-1]["text"]=="回答"


@pytest.mark.asyncio
async def test_api_stream_keeps_runtime_sse_contract(offline, monkeypatch):
    import json
    from gba_policy.api import chat as api
    async def leaf(thread): return thread
    class Request:
        async def is_disconnected(self): return False
    monkeypatch.setattr(service,"graph",graph_for())
    monkeypatch.setattr(api,"_get_active_leaf_thread",leaf)
    response=await api.chat_sse(api.ChatRequest(thread_id="sse-runtime",query="问题"),Request(),{"workspace_id":"default_chat"})
    frames=[frame async for frame in response.body_iterator]
    runtime_frames=[json.loads(frame.split("data: ",1)[1]) for frame in frames if frame.startswith("event: runtime")]
    assert runtime_frames[0]["runtime"]["status"]=="running"
    assert runtime_frames[-1]["runtime"]["status"]=="done"
    assert runtime_frames[-1]["runtime"]["steps"][0]["sources"][0]["chunk_id"]=="policy_1"
    assert frames[-1]=="event: done\ndata: [DONE]\n\n"
    assert not service._active_tasks


@pytest.mark.asyncio
async def test_preface_boundary_survives_stream_stop_and_history(offline, monkeypatch):
    monkeypatch.setattr(service, "graph", graph_for(preface=True))
    events = [event async for event in service.chat_stream("问题", "preface-boundary", "default_chat")]
    answer = (await service.get_messages_from_thread("preface-boundary"))[-1]
    start = answer["runtime"]["answerStart"]
    assert answer["text"][:start] == "检索前导语"
    assert answer["text"][start:] == "这是逐字输出的正文。"
    assert events[-1]["runtime"]["answerStart"] == start
    monkeypatch.setattr(service, "graph", graph_for(preface=True, tool_wait=True))
    _, messages = await cancel_when("stop-preface-boundary", lambda event, _: event["type"] == "tool_call")
    assert messages[-1]["runtime"]["answerStart"] == len(messages[-1]["text"]) == len("检索前导语")


def test_old_presentation_recovers_last_tool_boundary_without_changing_text():
    intro = "先核实🌤。"
    middle = "再核实一份。"
    text = intro + middle + "最终回答。"
    human = HumanMessage(content="问题", additional_kwargs={"presentation": {
        "text": text, "runtime": {"status": "done", "phase": "done", "steps": [], "elapsedMs": 1000},
    }})
    def call(id, content):
        return AIMessage(content=content, tool_calls=[{"id": id, "name": "search_policy", "args": {"query": "广州"}}])
    raw = [human, call("a", intro), ToolMessage(content="条款", tool_call_id="a"),
           call("b", middle), ToolMessage(content="条款", tool_call_id="b"), AIMessage(content="最终回答。")]
    answer = service._flatten_messages(raw)[-1]
    assert answer["text"] == text
    assert answer["runtime"]["answerStart"] == len(intro + middle)
    human.additional_kwargs["presentation"]["text"] = "与原始消息不一致的已保存文本"
    assert "answerStart" not in service._flatten_messages(raw)[-1]["runtime"]


@pytest.mark.asyncio
async def test_reasoning_segments_stream_in_tool_order_and_replay(offline, monkeypatch):
    monkeypatch.setattr(service, "graph", graph_for(preface=True, reasoning=True))
    events = [event async for event in service.chat_stream("问题", "reasoning-order", "default_chat")]
    final = events[-1]["runtime"]
    segments = final["reasoningSteps"]
    assert [step["text"] for step in segments] == ["先核实", "再核对"]
    assert [step["afterTools"] for step in segments] == [0, 1]
    assert all(step["status"] == "done" for step in segments)
    assert len({step["id"] for step in segments}) == 2
    chunks = [event for event in events if event["type"] == "reasoning"]
    assert len(chunks) == 4
    assert [event["afterTools"] for event in chunks] == [0, 0, 1, 1]
    answer = (await service.get_messages_from_thread("reasoning-order"))[-1]
    assert answer["runtime"]["reasoningSteps"] == [{**step, "truncated": False} for step in segments]
    assert "先核实" not in answer["text"] and "再核对" not in answer["text"]


@pytest.mark.asyncio
async def test_reasoning_history_limit_does_not_shorten_live_segments(offline, monkeypatch):
    monkeypatch.setattr(service, "graph", graph_for(preface=True, reasoning=True))
    monkeypatch.setattr(service, "REASONING_STORE_LIMIT", 4)
    events = [event async for event in service.chat_stream("问题", "reasoning-limit", "default_chat")]
    streamed = events[-1]["runtime"]["reasoningSteps"]
    saved = (await service.get_messages_from_thread("reasoning-limit"))[-1]["runtime"]["reasoningSteps"]
    assert "".join(step["text"] for step in streamed) == "先核实再核对"
    assert "".join(step["text"] for step in saved) == "先核实再"
    assert saved[1]["truncated"] is True


@pytest.mark.asyncio
async def test_stop_during_reasoning_keeps_received_segment_and_status(offline, monkeypatch):
    monkeypatch.setattr(service, "graph", graph_for(preface=True, reasoning=True))
    events, messages = await cancel_when("stop-reasoning", lambda event, _: event["type"] == "reasoning")
    saved = messages[-1]
    assert saved["phase"] == "stopped"
    assert saved["runtime"]["reasoningSteps"][0]["status"] == "stopped"
    assert saved["runtime"]["reasoningSteps"][0]["text"] == "".join(event["content"] for event in events if event["type"] == "reasoning")
    assert saved["text"] == ""


@pytest.mark.asyncio
async def test_retry_stops_failed_reasoning_block_before_starting_another(offline, monkeypatch):
    broken = ReasoningFakeChatModel(responses=["失败回答"], error_on_chunk_number=0)
    recovered = ReasoningFakeChatModel(responses=["恢复回答"])
    async def retry(state):
        try:
            await broken.ainvoke(state["messages"])
        except Exception:
            pass
        return {"messages": [await recovered.ainvoke(state["messages"])]}
    builder = StateGraph(OverAllState)
    builder.add_node("retry", retry)
    builder.add_edge(START, "retry")
    builder.add_edge("retry", END)
    monkeypatch.setattr(service, "graph", builder.compile(checkpointer=InMemorySaver()))
    events = [event async for event in service.chat_stream("问题", "reasoning-retry", "default_chat")]
    segments = events[-1]["runtime"]["reasoningSteps"]
    assert [step["status"] for step in segments] == ["error", "done"]
