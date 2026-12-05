import asyncio
import io
import json
import os
from uuid import uuid4

import httpx
import pytest
from PIL import Image


async def test_accounts_and_deepseek_credentials(monkeypatch, tmp_path):
    if os.getenv("GBA_ACCOUNT_TEST_DB") != "1":
        pytest.skip("需要显式开启 PostgreSQL 账号集成测试")
    from gba_policy.api import accounts as api_accounts, chat as api_chat
    from gba_policy.chat import graph as graph_module
    from gba_policy.chat.model_options import deepseek_credentials, request_model
    from gba_policy.db.pg_store import get_pool
    from gba_policy.attachments import store as attachment_store
    from gba_policy.main import app
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    monkeypatch.setenv("ACCOUNT_SECRET", "test-" + uuid4().hex)
    monkeypatch.setenv("SMTP_USER", "sender@example.test")
    monkeypatch.setenv("SMTP_AUTH_CODE", "offline-test")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@example.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-test-password")
    monkeypatch.setattr(attachment_store, "ATTACHMENT_DIR", tmp_path)
    monkeypatch.setattr(graph_module, "agent", create_agent(model=FakeListChatModel(responses=["验证回复"])))
    codes, credentials = {}, {}
    monkeypatch.setattr(api_accounts, "send_registration_code", lambda _, email, code: codes.update({email: code}))
    original_stream = api_chat.chat_stream

    async def observe_stream(query, thread_id, **kwargs):
        await asyncio.sleep(0)
        credentials[query] = deepseek_credentials()
        assert request_model().openai_api_key.get_secret_value() == credentials[query][1]
        async for event in original_stream(query, thread_id, **kwargs):
            yield event

    monkeypatch.setattr(api_chat, "chat_stream", observe_stream)
    transport = httpx.ASGITransport(app=app)
    base = "http://test"
    marker = uuid4().hex
    alice_email = f"alice-{marker}@example.test"
    bob_email = f"bob-{marker}@example.test"

    async def register(client, email, name, locale):
        assert (await client.post("/api/accounts/registration-code", json={"email": email})).status_code == 200
        form = {"email": email, "name": name, "locale": locale, "password": "account-test-password", "code": codes[email]}
        result = await client.post("/api/accounts/register", json=form)
        assert result.status_code == 201, result.text
        assert "httponly" in result.headers["set-cookie"].lower()
        assert result.json()["name"] == name
        assert result.json()["has_api_key"] is False
        assert (await client.post("/api/accounts/register", json=form)).status_code == 400
        return result.json()["id"]

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url=base) as alice,
        httpx.AsyncClient(transport=transport, base_url=base) as bob,
        httpx.AsyncClient(transport=transport, base_url=base) as admin,
    ):
        assert (await alice.get("/api/chat/threads")).status_code == 401
        alice_id = await register(alice, alice_email, "小雨", "zh-HK")
        bob_id = await register(bob, bob_email, "Bob", "en")
        alice_thread, bob_thread = uuid4().hex, uuid4().hex
        assert (await alice.post("/api/chat/stream", json={"thread_id": alice_thread, "query": "Alice"})).status_code == 409
        for client, key in ((alice, "sk-alice-fixture"), (bob, "sk-bob-fixture")):
            saved = await client.put("/api/accounts/me/deepseek-key", json={"key": key})
            assert saved.status_code == 200 and saved.json()["has_api_key"]
            assert key not in saved.text

        pool = await get_pool()
        async with pool.connection() as conn:
            stored = await (await conn.execute("SELECT api_key FROM accounts WHERE id = %s", (alice_id,))).fetchone()
            assert b"sk-alice-fixture" not in stored["api_key"]

        updated = await alice.patch("/api/accounts/me", json={"name": "小雨账号", "locale": "en"})
        assert updated.json()["locale"] == "en"
        image = io.BytesIO()
        Image.new("RGB", (24, 32), "green").save(image, "PNG")
        result = await alice.put("/api/accounts/me/avatar", files={"file": ("avatar.png", image.getvalue(), "image/png")})
        assert result.json()["avatar"].startswith("data:image/webp;base64,")

        left, right = await asyncio.gather(
            alice.post("/api/chat/stream", json={"thread_id": alice_thread, "query": "Alice"}),
            bob.post("/api/chat/stream", json={"thread_id": bob_thread, "query": "Bob", "workspace_id": f"account_{alice_id}"}),
        )
        for response in (left, right):
            chunks = [json.loads(frame.split("\ndata: ", 1)[1])["content"]
                      for frame in response.text.split("\n\n") if frame.startswith("event: message\n")]
            assert "".join(chunks) == "验证回复", response.text
        assert credentials["Alice"] == ("https://api.deepseek.com", "sk-alice-fixture")
        assert credentials["Bob"] == ("https://api.deepseek.com", "sk-bob-fixture")
        assert [row["thread_id"] for row in (await bob.get("/api/chat/threads")).json()["data"]["threads"]] == [bob_thread]
        assert (await bob.post("/api/chat/history", json={"thread_id": alice_thread})).status_code == 404
        assert (await bob.request("DELETE", "/api/chat/thread", json={"thread_id": alice_thread})).status_code == 404
        assert (await bob.get("/api/admin/users")).status_code == 401

        signed_in = await admin.post("/api/admin/login", json={"email": "admin@example.test", "password": "admin-test-password"})
        assert signed_in.status_code == 200
        assert (await admin.get("/api/chat/threads")).status_code == 401
        assert alice_email in (await admin.get("/api/admin/users")).text
        assert "sk-alice-fixture" not in (await admin.get(f"/api/admin/users/{alice_id}")).text
        assert (await admin.delete(f"/api/admin/users/{alice_id}/deepseek-key")).json()["has_api_key"] is False
        result = await admin.patch(f"/api/admin/users/{alice_id}", json={
            "email": alice_email, "name": "小雨", "locale": "zh-CN", "password": "replacement-password",
        })
        assert result.status_code == 200
        assert (await alice.get("/api/accounts/me")).status_code == 401
        assert (await alice.post("/api/accounts/login", json={"email": alice_email, "password": "replacement-password"})).status_code == 200
        assert (await alice.post("/api/accounts/logout")).status_code == 204
        assert (await alice.get("/api/accounts/me")).status_code == 401
        assert (await admin.delete(f"/api/admin/users/{bob_id}")).status_code == 204
        assert (await bob.get("/api/accounts/me")).status_code == 401
        assert (await admin.get(f"/api/admin/users/{bob_id}")).status_code == 404
        assert "sk-alice-fixture" not in left.text


@pytest.mark.parametrize("registered", [False, True])
async def test_original_account_claims_legacy_history_and_cannot_be_deleted(registered, monkeypatch):
    if os.getenv("GBA_ACCOUNT_TEST_DB") != "1":
        pytest.skip("需要显式开启 PostgreSQL 账号集成测试")
    from fastapi import FastAPI
    from psycopg import AsyncConnection, sql
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    from gba_policy.accounts import store
    from gba_policy.accounts.bootstrap import ensure_original_account
    from gba_policy.accounts.security import password_digest
    from gba_policy.api.accounts import admin, router
    from gba_policy.attachments.store import init_attachments
    from gba_policy.config import DB_URI
    from gba_policy.db import pg_store

    email, name, password = "original@example.test", "测试昵称", "test-original-password"
    monkeypatch.setenv("ORIGINAL_ACCOUNT_EMAIL", email)
    monkeypatch.setenv("ORIGINAL_ACCOUNT_NAME", name)
    monkeypatch.setenv("ORIGINAL_ACCOUNT_PASSWORD_HASH", password_digest(password))
    monkeypatch.setenv("ADMIN_EMAIL", email)
    monkeypatch.setenv("ADMIN_PASSWORD", "separate-admin-password")
    schema = "original_account_" + uuid4().hex
    statement = sql.Identifier(schema)
    async with await AsyncConnection.connect(DB_URI, autocommit=True) as connection:
        await connection.execute(sql.SQL("CREATE SCHEMA {}").format(statement))
        try:
            async with AsyncConnectionPool(DB_URI, kwargs={"options": f"-c search_path={schema}",
                                                          "autocommit": True, "row_factory": dict_row}) as pool:
                monkeypatch.setattr(pg_store, "_pool", pool)
                await pg_store.init_db(pool)
                await store.init_accounts(pool)
                await init_attachments(pool)
                workspace = "default_chat"
                async with pool.connection() as conn:
                    if registered:
                        workspace = "personal_chat"
                        await conn.execute("INSERT INTO workspaces (workspace_id, name, mode) VALUES (%s, 'Personal', 'chat')", (workspace,))
                        await conn.execute("""
                            INSERT INTO accounts (id, workspace_id, email, name, password_hash, locale)
                            VALUES ('registered', %s, %s, 'Before migration', 'old-hash', 'en')
                        """, (workspace, email))
                        await conn.execute("INSERT INTO threads (thread_id, workspace_id) VALUES ('personal', %s)", (workspace,))
                    await conn.execute("INSERT INTO threads (thread_id, workspace_id) VALUES ('old-test', 'default_chat')")
                    await conn.execute("""
                        INSERT INTO attachments (id, workspace_id, draft_id, thread_id, access_key, name, mime, kind, size, page_count)
                        VALUES ('sample-file', 'default_chat', 'draft', 'old-test', 'access', 'sample.txt', 'text/plain', 'document', 1, 1)
                    """)

                await ensure_original_account(pool)
                account_id = await store.authenticate(email, password)
                assert (await store.get_profile(account_id))["workspace_id"] == workspace
                async with pool.connection() as conn:
                    rows = await (await conn.execute("SELECT thread_id FROM threads WHERE workspace_id = %s", (workspace,))).fetchall()
                    assert {row["thread_id"] for row in rows} == ({"old-test", "personal"} if registered else {"old-test"})
                    file = await (await conn.execute("SELECT workspace_id, thread_id FROM attachments WHERE id = 'sample-file'")).fetchone()
                    assert file == {"workspace_id": workspace, "thread_id": "old-test"}

                app = FastAPI()
                app.include_router(router)
                app.include_router(admin)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    result = await client.post("/api/accounts/login", json={"email": email, "password": password})
                    assert result.json()["is_original"] and result.json()["name"] == name
                    assert (await client.get("/api/admin/users")).status_code == 401
                    assert (await client.post("/api/admin/login", json={"email": email, "password": "separate-admin-password"})).status_code == 200
                    assert (await client.delete(f"/api/admin/users/{account_id}")).status_code == 409

                await store.admin_update(account_id, email, "After bootstrap", "en", "replacement-password")
                await ensure_original_account(pool)
                assert await store.authenticate(email, "replacement-password") == account_id
                assert (await store.get_profile(account_id))["name"] == "After bootstrap"
        finally:
            await connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(statement))
