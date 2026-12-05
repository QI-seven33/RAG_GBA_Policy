"""新文件API的离线契约测试：不连接真实数据库，不上传用户附件，不产生API费用。"""
import asyncio
from contextlib import asynccontextmanager
import io
import json
import time
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import HumanMessage
from gba_policy.attachments import context, parser


@pytest.fixture
def documents(tmp_path, monkeypatch):
    rows = {}

    async def find(id):
        return rows[id]

    monkeypatch.setattr(context.store, "find", find)
    monkeypatch.setattr(context.store, "folder", lambda id: tmp_path / id)
    monkeypatch.setattr(context, "native_documents_enabled", lambda: True)

    def add(text="附件正文", mime="application/pdf", kind="document", name="材料.pdf"):
        id = str(uuid4())
        directory = tmp_path / id
        directory.mkdir()
        (directory / "original").write_bytes(b"original-file-bytes")
        (directory / "parsed.json").write_text(json.dumps({"pages": [{"page": 1, "text": text}]}), encoding="utf-8")
        rows[id] = {"id": id, "mime": mime, "kind": kind, "name": name}
        return {"id": id, "name": name, "kind": kind, "pageCount": 1}

    return add, rows


class FakePool:
    def __init__(self, rows):
        self.records = {id: {"remote_id": None, "remote_expires": None, "remote_purpose": None} for id in rows}
        self.locks = {id: asyncio.Lock() for id in rows}

    @asynccontextmanager
    async def connection(self):
        pool = self

        class Connection:
            lock = None

            @asynccontextmanager
            async def transaction(self):
                try:
                    yield self
                finally:
                    if self.lock:
                        self.lock.release()

            async def execute(self, sql, params):
                if "pg_advisory" in sql:
                    self.lock = pool.locks[params[0]]
                    await self.lock.acquire()
                elif sql.startswith("SELECT remote"):
                    self.record = dict(pool.records[params[0]])
                elif sql.startswith("UPDATE"):
                    remote, expiry, purpose, fingerprint, id = params
                    pool.records[id].update(remote_id=remote, remote_expires=expiry, remote_purpose=purpose,
                                            remote_key_fingerprint=fingerprint)
                return self

            async def fetchone(self):
                return self.record

        yield Connection()


async def wire_pool(rows, monkeypatch):
    pool = FakePool(rows)

    async def get_pool():
        return pool

    monkeypatch.setattr(context, "get_pool", get_pool)
    return pool


async def test_purpose_order_cache_concurrency_and_expiry(documents, monkeypatch):
    add, rows = documents
    ref = add(name="政" * 175 + ".pdf")
    row = rows[ref["id"]]
    pool = await wire_pool(rows, monkeypatch)
    captured = []

    async def remote(request):
        captured.append(request)
        data = request.content
        assert data.index(b'name="purpose"') < data.index(b'name="file"')
        assert b"rich_layout_recognition" in data or b"text_recognition" in data
        assert b'filename="' + row["name"].encode() not in data
        return httpx.Response(200, json={"id": f"file-api-{len(captured)}", "expires_at": time.time() + 86400})

    async with httpx.AsyncClient(transport=httpx.MockTransport(remote)) as client:
        monkeypatch.setattr(context, "_client", lambda: client)
        ids = await asyncio.gather(*(context.remote_file_id(row, "rich_layout_recognition") for _ in range(3)))
        assert ids == ["file-api-1"] * 3 and len(captured) == 1
        assert await context.remote_file_id(row, "text_recognition") == "file-api-2"
        pool.records[ref["id"]]["remote_expires"] = 0
        assert await context.remote_file_id(row, "text_recognition") == "file-api-3"
        from gba_policy.chat.model_options import use_request_credentials
        with use_request_credentials("test-rotated-key"):
            assert await context.remote_file_id(row, "text_recognition") == "file-api-4"
            assert await context.remote_file_id(row, "text_recognition") == "file-api-4"
        assert captured[-1].headers["Authorization"] == "Bearer test-rotated-key"


async def test_text_upload_is_utf8_and_user_data(documents, monkeypatch):
    add, rows = documents
    ref = add(text="人才落户材料", mime="text/plain", name="粘贴.txt")
    await wire_pool(rows, monkeypatch)

    def remote(request):
        assert b"user_data" in request.content
        assert "人才落户材料".encode() in request.content
        assert b"original-file-bytes" not in request.content
        return httpx.Response(200, json={"id": "file-api-text"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(remote)) as client:
        monkeypatch.setattr(context, "_client", lambda: client)
        assert await context.remote_file_id(rows[ref["id"]]) == "file-api-text"


async def test_native_input_and_history_are_separate(documents, monkeypatch):
    add, _ = documents
    ref = add()
    calls = []

    async def upload(row, purpose):
        calls.append(purpose)
        return "file-api-document"

    monkeypatch.setattr(context, "remote_file_id", upload)
    messages = [HumanMessage(content="请读文件", additional_kwargs={"attachments": [ref]})]
    before = messages[0].model_dump_json()
    rich = await context.model_messages(messages)
    assert calls == [context.DEEPSEEK_DOCUMENT_PURPOSE]
    assert {"type": "file", "file_id": "file-api-document"} in rich[0].content
    assert messages[0].model_dump_json() == before
    assert "file-api-" not in before and "附件正文" not in before


async def test_request_limit_counts_repeated_references(documents, monkeypatch):
    add, _ = documents
    ref = add()
    calls = []

    async def upload(row, purpose):
        calls.append(row["id"])
        return "file-api-reused"

    monkeypatch.setattr(context, "remote_file_id", upload)
    messages = [HumanMessage(content=str(i), additional_kwargs={"attachments": [ref]}) for i in range(23)]
    rich = await context.model_messages(messages)
    assert sum(b.get("type") == "file" for m in rich for b in m.content) == 20
    assert len(calls) == 1
    assert all("read_attachment" in m.content[-1]["text"] for m in rich[:3])


async def test_text_budget_prioritizes_latest_without_dropping_manifest(documents, monkeypatch):
    add, _ = documents
    refs = [add(text="x" * (350 * 1024)) for _ in range(2)]

    async def upload(row, purpose):
        return "file-api-" + row["id"]

    monkeypatch.setattr(context, "remote_file_id", upload)
    rich = await context.model_messages([HumanMessage(content="读文件", additional_kwargs={"attachments": refs})])
    blocks = rich[0].content
    assert [b["file_id"] for b in blocks if b["type"] == "file"] == ["file-api-" + refs[1]["id"]]
    assert refs[0]["id"] in blocks[0]["text"]


async def test_native_failure_and_disable_keep_local_tool_path(documents, monkeypatch):
    add, _ = documents
    ref = add()
    calls = []

    async def unavailable(row, purpose):
        calls.append(row["id"])
        raise ValueError("proxy has not upgraded")

    monkeypatch.setattr(context, "remote_file_id", unavailable)
    messages = [HumanMessage(content="问", additional_kwargs={"attachments": [ref, ref]})]
    rich = await context.model_messages(messages)
    assert len(calls) == 1
    assert not any(b["type"] == "file" for b in rich[0].content)
    assert "本次未提供原生文件块" in rich[0].content[-1]["text"]
    monkeypatch.setattr(context, "native_documents_enabled", lambda: False)
    await context.model_messages(messages)
    assert len(calls) == 1


async def test_cancellation_is_not_swallowed(documents, monkeypatch):
    add, _ = documents
    ref = add()

    async def cancelled(row, purpose):
        raise asyncio.CancelledError()

    monkeypatch.setattr(context, "remote_file_id", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await context.model_messages([HumanMessage(content="问", additional_kwargs={"attachments": [ref]})])


def test_image_only_docx_requires_native_mode(tmp_path):
    from docx import Document
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), "blue").save(buf, format="PNG")
    buf.seek(0)
    doc = Document()
    doc.add_picture(buf)
    path = tmp_path / "original"
    doc.save(path)
    with pytest.raises(ValueError, match="没有可提取的文字"):
        parser.parse(path, ".docx")
    assert parser.parse(path, ".docx", native_documents=True)["pages"][0]["requires_native"]
