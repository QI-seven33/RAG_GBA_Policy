"""附件解析与完整 API/PG/checkpoint 流程。DB 测试使用随机独立 schema，不读写用户会话。

运行：GBA_ATTACHMENT_TEST_DB=1 pytest tests/test_attachments.py
DeepSeek Files/Vision 使用 HTTP MockTransport，真实验证请求形状，不产生模型费用。
"""

import asyncio
import io
import json
import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from gba_policy.attachments.parser import parse


def image_bytes():
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (520, 280), "#edf5ff")
    ImageDraw.Draw(image).text(
        (30, 110), "GBA POLICY / Attachment preview", fill="#356fba"
    )
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_text_keeps_all_content_and_rejects_binary(tmp_path):
    path = tmp_path / "original"
    text = "青年就业政策材料\n" * 10000
    path.write_bytes(text.encode("utf-8"))
    assert parse(path, ".txt")["pages"][0]["text"] == text
    path.write_bytes(b"abc\x00def")
    with pytest.raises(ValueError):
        parse(path, ".txt")


def test_word_paragraph_and_table_order(tmp_path):
    from docx import Document

    document = Document()
    document.add_paragraph("第一段")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "城市"
    table.cell(0, 1).text = "广州"
    document.add_paragraph("最后一段")
    path = tmp_path / "original"
    document.save(path)
    assert parse(path, ".docx")["pages"][0]["text"] == "第一段\n城市 | 广州\n最后一段"


def test_pdf_scan_detection_and_page_limit(tmp_path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(300, 300)
    path = tmp_path / "original"
    writer.write(path)
    assert parse(path, ".pdf")["pages"][0]["scan"] is True
    for _ in range(100):
        writer.add_blank_page(300, 300)
    writer.write(path)
    with pytest.raises(ValueError, match="100"):
        parse(path, ".pdf")


def test_actual_image_content_and_thumbnail(tmp_path):
    path = tmp_path / "original"
    path.write_bytes(image_bytes())
    assert parse(path, ".jpg")["mime"] == "image/png"
    assert (tmp_path / "thumbnail.jpg").exists()
    path.write_bytes(b"not an image")
    with pytest.raises(Exception):
        parse(path, ".jpg")


@asynccontextmanager
async def verification_app(directory: Path):
    from gba_policy.config import DB_URI
    from gba_policy.db import pg_store
    from gba_policy.attachments import store, context
    from gba_policy.chat import service
    from gba_policy.chat.state import OverAllState
    from gba_policy.api.chat import router as chat_router
    from gba_policy.api.attachments import router as files_router
    from gba_policy.accounts.dependencies import require_user
    from gba_policy.accounts import store as accounts
    from api_exception import register_exception_handlers

    schema = "attachment_test_" + uuid4().hex
    admin = await AsyncConnection.connect(DB_URI, autocommit=True)
    await admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    pool = AsyncConnectionPool(
        DB_URI,
        open=False,
        kwargs={
            "autocommit": True,
            "row_factory": dict_row,
            "prepare_threshold": None,
            "options": f"-c search_path={schema}",
        },
    )
    await pool.open(wait=True)
    previous = (
        pg_store._pool,
        service.db_connection,
        service.graph,
        service.checkpointer,
        store.ATTACHMENT_DIR,
        context._client,
    )
    requests = []

    def remote(request):
        requests.append(request)
        if request.url.path == "/files":
            assert (
                b'name="purpose"' in request.content and b"user_data" in request.content
            )
            return httpx.Response(
                200, json={"id": "file-api-test-image", "expires_at": 9999999999}
            )
        body = json.loads(request.content)
        assert body["messages"][0]["content"][1]["image_url"]["url"].startswith(
            "data:image/png;base64,"
        )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": "扫描页测试文字：办理材料包括学历证明。"
                        },
                    }
                ]
            },
        )

    remote_client = httpx.AsyncClient(transport=httpx.MockTransport(remote))
    pg_store._pool = pool
    service.db_connection = pool
    store.ATTACHMENT_DIR = directory
    context._client = lambda: remote_client
    try:
        await pg_store.init_db(pool)
        await store.init_attachments(pool)
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        service.checkpointer = saver
        answer_model = FakeListChatModel(
            responses=["这是离线验证回复，附件已保持为独立卡片。"]
        )

        async def prepare(state):
            human = next(m for m in reversed(state["messages"]) if m.type == "human")
            refs = human.additional_kwargs.get("attachments", [])
            docs = [r for r in refs if r["kind"] == "document"]
            if not docs:
                return {}
            return {
                "messages": [
                    AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "id": str(uuid4()),
                                "name": "read_attachment",
                                "args": {"attachment_id": docs[0]["id"]},
                            }
                        ],
                    )
                ]
            }

        async def answer(state):
            rich = await context.model_messages(state["messages"])
            # 实际模型适配不改原消息，也不将 file_id 写回持久化状态。
            assert all(
                isinstance(m.content, str)
                for m in state["messages"]
                if m.type == "human"
            )
            return {"messages": [await answer_model.ainvoke(rich)]}

        graph = StateGraph(OverAllState)
        graph.add_node("prepare", prepare)
        graph.add_node("tools", ToolNode([context.read_attachment]))
        graph.add_node("answer", answer)
        graph.add_edge(START, "prepare")
        graph.add_conditional_edges(
            "prepare",
            lambda s: (
                "tools"
                if isinstance(s["messages"][-1], AIMessage)
                and s["messages"][-1].tool_calls
                else "answer"
            ),
        )
        graph.add_edge("tools", "answer")
        graph.add_edge("answer", END)
        service.graph = graph.compile(checkpointer=saver)
        app = FastAPI()
        register_exception_handlers(app)
        app.include_router(chat_router)
        app.include_router(files_router)
        app.dependency_overrides[require_user] = lambda: {"workspace_id": "default_chat"}
        load_key = accounts.load_api_key

        async def local_test_key(user):
            return "test-attachment-key"

        accounts.load_api_key = local_test_key
        app.state.remote_requests = requests
        try:
            yield app
        finally:
            accounts.load_api_key = load_key
    finally:
        (
            pg_store._pool,
            service.db_connection,
            service.graph,
            service.checkpointer,
            store.ATTACHMENT_DIR,
            context._client,
        ) = previous
        await remote_client.aclose()
        await pool.close()
        await admin.execute(
            sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
        )
        await admin.close()


@pytest.fixture
async def api(tmp_path):
    if os.getenv("GBA_ATTACHMENT_TEST_DB") != "1":
        pytest.skip("显式开启独立 schema 的数据库测试")
    async with verification_app(tmp_path) as app:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, app


async def upload(client, name, data, draft=None):
    draft = draft or str(uuid4())
    response = await client.post(
        "/api/attachments",
        files={"file": (name, data)},
        data={"draft_id": draft, "workspace_id": "default_chat"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"], draft


async def send(client, thread, refs, draft, query="读取附件"):
    response = await client.post(
        "/api/chat/stream",
        json={
            "thread_id": thread,
            "query": query,
            "attachment_ids": [r["id"] for r in refs],
            "draft_id": draft,
        },
    )
    assert response.status_code == 200, response.text
    assert "event: error" not in response.text, response.text
    return response


async def test_api_upload_history_scope_and_replay(api):
    client, app = api
    ref, draft = await upload(
        client, "青年就业材料.txt", "学历：硕士\n年龄：28 岁".encode()
    )
    response = await send(client, "test-thread", [ref], draft)
    assert "read_attachment" in response.text
    history = (
        await client.post("/api/chat/history", json={"thread_id": "test-thread"})
    ).json()["data"]["messages"]
    assert (
        history[0]["text"] == "读取附件"
        and history[0]["attachments"][0]["id"] == ref["id"]
    )
    assert "学历" not in history[0]["text"]
    assert history[-1]["runtime"]["steps"][0]["name"] == "read_attachment"
    assert "学历" in history[-1]["runtime"]["steps"][0]["detail"]
    assert "sources" not in history[-1]
    denied = await client.post(
        "/api/chat/stream",
        json={
            "thread_id": "other-thread",
            "query": "读取",
            "attachment_ids": [ref["id"]],
        },
    )
    assert denied.status_code == 403
    branch = (
        await client.post(
            "/api/chat/regenerate",
            json={"thread_id": "test-thread", "message_id": history[-1]["messageId"]},
        )
    ).json()["data"]
    assert branch["attachments"][0]["id"] == ref["id"] and branch["query"] == "读取附件"
    await send(client, "test-thread", branch["attachments"], None)
    current = (
        await client.post("/api/chat/history", json={"thread_id": "test-thread"})
    ).json()["data"]["messages"]
    edit = (
        await client.post(
            "/api/chat/edit-resend",
            json={
                "thread_id": "test-thread",
                "message_id": current[0]["messageId"],
                "new_content": "换一个问题",
            },
        )
    ).json()["data"]
    assert edit["attachments"][0]["id"] == ref["id"]
    await send(client, "test-thread", edit["attachments"], None, query=edit["query"])
    switched = await client.post(
        "/api/chat/version/switch",
        json={
            "thread_id": "test-thread",
            "version_group_id": edit["version_group_id"],
            "branch_num": 0,
        },
    )
    assert switched.json()["data"]["messages"][0]["attachments"][0]["id"] == ref["id"]

    bad = await client.get(f"/api/attachments/{ref['id']}/content?key=wrong")
    assert bad.status_code == 404
    assert (
        await client.get(
            f"/api/attachments/{ref['id']}/content", params={"key": ref["accessKey"]}
        )
    ).content.startswith("学历".encode())
    assert (
        await client.request(
            "DELETE", "/api/chat/thread", json={"thread_id": "test-thread"}
        )
    ).status_code == 200
    assert (
        await client.get(
            f"/api/attachments/{ref['id']}/content", params={"key": ref["accessKey"]}
        )
    ).status_code == 404


async def test_image_file_api_cached_and_attachment_only(api):
    client, app = api
    ref, draft = await upload(client, "预览.png", image_bytes())
    await send(client, "image-thread", [ref], draft, query="")
    await send(client, "image-thread", [], None, query="再看看图片")
    assert sum(r.url.path == "/files" for r in app.state.remote_requests) == 1
    history = (
        await client.post("/api/chat/history", json={"thread_id": "image-thread"})
    ).json()["data"]["messages"]
    assert history[0]["text"] == "" and history[0]["attachments"][0]["kind"] == "image"
    assert "file-api-" not in json.dumps(history)
    threads = (await client.get("/api/chat/threads")).json()["data"]["threads"]
    assert threads[0]["title"] == "预览.png"


async def test_scanned_pdf_ocr_cached_and_upload_failures(api):
    from pypdf import PdfWriter
    from gba_policy.attachments.context import read_document

    client, app = api
    writer = PdfWriter()
    writer.add_blank_page(300, 300)
    buffer = io.BytesIO()
    writer.write(buffer)
    ref, draft = await upload(client, "扫描件.pdf", buffer.getvalue())
    assert "扫描页测试文字" in await read_document(ref["id"], {ref["id"]})
    await read_document(ref["id"], {ref["id"]})
    assert len(app.state.remote_requests) == 1
    bad = await client.post(
        "/api/attachments",
        files={"file": ("伪造.pdf", b"plain text")},
        data={"draft_id": draft, "workspace_id": "default_chat"},
    )
    assert bad.status_code == 422
    bad = await client.post(
        "/api/attachments",
        files={"file": ("old.doc", b"text")},
        data={"draft_id": draft, "workspace_id": "default_chat"},
    )
    assert bad.status_code == 415
    await client.delete(
        f"/api/attachments/{ref['id']}", params={"key": ref["accessKey"]}
    )
    assert (
        await client.get(
            f"/api/attachments/{ref['id']}/content", params={"key": ref["accessKey"]}
        )
    ).status_code == 404


async def test_langchain_deepseek_outgoing_image_payload():
    from gba_policy.attachments.deepseek_adapter import DeepSeekChatOpenAI
    from langchain_core.messages import HumanMessage

    captured = []

    def remote(request):
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "test-completion",
                "object": "chat.completion",
                "created": 0,
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "图片已读取"},
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(remote)) as client:
        model = DeepSeekChatOpenAI(
            model="deepseek-flash",
            api_key="test",
            base_url="https://api.deepseek.com",
            http_async_client=client,
        )
        answer = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "查看图片"},
                        {"type": "file", "file_id": "file-api-test"},
                    ]
                )
            ]
        )
    assert answer.content == "图片已读取"
    assert captured[0]["messages"][0]["content"][1] == {
        "type": "file",
        "file_id": "file-api-test",
    }
