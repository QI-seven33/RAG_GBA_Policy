import asyncio
import os
from uuid import uuid4

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage


def run(coro):
    if os.name == "nt":
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(coro)
    return asyncio.run(coro)


def test_chat_postgres_branches_history_archive_and_delete(monkeypatch):
    """真实 PostgreSQL 和 LangGraph；固定模型回答，使回归检查不依赖外部付费 API。"""
    from gba_policy.chat import graph as graph_module
    from gba_policy.chat import service
    from gba_policy.chat.archive import archive_messages

    monkeypatch.setattr(graph_module, "agent", create_agent(
        model=FakeListChatModel(responses=["测试回复"]),
        middleware=[graph_module.inject_timestamp],
    ))

    async def scenario():
        thread = "test_" + uuid4().hex
        await service.init_agent_service()
        try:
            events = [event async for event in service.chat_stream("广州青年就业见习补贴条件", thread, "default_chat")]
            assert "".join(event["content"] for event in events if event["type"] == "text") == "测试回复"
            history = await service.get_conversation_messages_paginated(thread, limit=1)
            assert history["total"] == 2
            assert history["has_more"] is True
            assert history["messages"][0]["createdAt"]
            all_messages = await service.get_messages_from_thread(thread)
            user, assistant = all_messages

            branch = await service.create_version_branch(thread, user["messageId"], "深圳高校毕业生就业补贴条件", "edit")
            branch_events = [event async for event in service.chat_stream(
                branch["query"], branch["thread_id"], "default_chat",
                human_version_group_id=branch["human_version_group_id"],
                human_version_num=branch["human_version_num"],
                assistant_version_group_id=branch["assistant_version_group_id"],
                assistant_version_num=branch["assistant_version_num"],
            )]
            assert branch_events
            edited = await service.get_conversation_messages_paginated(thread)
            assert edited["messages"][0]["text"] == "深圳高校毕业生就业补贴条件"
            assert edited["messages"][0]["versionNum"] == 1
            versions = await service.get_message_versions(thread)
            assert [v["branch_num"] for v in versions[branch["version_group_id"]]] == [0, 1]
            await service.switch_active_version(thread, branch["version_group_id"], 0)
            assert (await service.get_conversation_messages_paginated(thread))["messages"][0]["text"] == "广州青年就业见习补贴条件"

            regenerated = await service.create_version_branch(thread, assistant["messageId"], None, "regenerate")
            assert regenerated["query"] == "广州青年就业见习补贴条件"
            assert regenerated["assistant_version_num"] == 1
            assert regenerated["human_version_num"] == 0

            await service.rename_conversation(thread, "回归检查")
            await service.set_conversation_pinned(thread, True)
            found = await service.search_conversations("default_chat", "回归检查")
            assert any(item["thread_id"] == thread and item["pinned"] for item in found)

            await archive_messages(service.db_connection, thread, thread, [HumanMessage(content="归档测试", id=uuid4().hex)])
            async with service.db_connection.connection() as connection:
                cursor = await connection.execute("SELECT COUNT(*) AS n FROM message_archive WHERE thread_id=%s", (thread,))
                assert (await cursor.fetchone())["n"] == 1

            # 并发分配必须得到不同编号；数据库唯一约束保护原来的重试逻辑。
            allocated = await asyncio.gather(*[
                service._allocate_branch_num_with_retry(thread, "parallel", lambda n: f"{thread}_b{n}_{uuid4().hex[:6]}", "edit", max_retries=8)
                for _ in range(4)
            ])
            assert len({item[0] for item in allocated}) == 4
        finally:
            await service.delete_conversation_thread(thread)
            assert (await service.get_conversation_messages_paginated(thread))["total"] == 0
            await service.shutdown_agent_service()

    run(scenario())


def test_stop_preserves_partial_reply(monkeypatch):
    from gba_policy.chat import graph as graph_module
    from gba_policy.chat import service
    monkeypatch.setattr(graph_module, "agent", create_agent(
        model=FakeListChatModel(responses=["逐字返回的中断测试"], sleep=0.03),
        middleware=[graph_module.inject_timestamp],
    ))

    async def scenario():
        thread = "test_stop_" + uuid4().hex
        await service.init_agent_service()
        received = asyncio.Event()
        chunks = []

        async def consume():
            async for event in service.chat_stream("中断测试", thread, "default_chat"):
                if event["type"] == "text":
                    chunks.append(event["content"])
                    received.set()

        try:
            task = asyncio.create_task(consume())
            await asyncio.wait_for(received.wait(), timeout=15)
            service._active_tasks[thread].cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            messages = await service.get_messages_from_thread(thread)
            assert chunks
            assert messages[-1]["text"] == "".join(chunks)
        finally:
            await service.delete_conversation_thread(thread)
            await service.shutdown_agent_service()

    run(scenario())


def test_api_contract_rejects_work_mode():
    from gba_policy.main import app
    from gba_policy.schemas.chat import ChatRequest
    from pydantic import ValidationError

    schema = app.openapi()
    assert "/api/chat/stream" in schema["paths"]
    assert "/api/chat/edit-resend" in schema["paths"]
    assert "post" not in schema["paths"]["/api/workspaces"]
    assert "mode" not in schema["components"]["schemas"]["ChatRequest"]["properties"]
    with pytest.raises(ValidationError):
        ChatRequest(thread_id="x", query="你好", mode="work")
