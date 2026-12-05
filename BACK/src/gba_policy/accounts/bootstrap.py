"""首次将旧问答工作区交给指定的普通账号。"""
# **启动时执行一次的迁移任务，把遗留的 `default_chat` 工作区（连同里面的会话和附件）认领给 `ORIGINAL_ACCOUNT_EMAIL` 指定的账号；账号不存在就新建它，已存在就接管旧数据，而且只执行一次，不允许它抢占已有工作区**
import os
import re
from uuid import uuid4

from gba_policy.accounts.security import email_address


async def ensure_original_account(pool) -> None:
    email = os.getenv("ORIGINAL_ACCOUNT_EMAIL", "").strip()
    if not email:
        return

    async with pool.connection() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('original_account', 0))")
        initialized = await (await conn.execute("SELECT 1 FROM accounts WHERE is_original")).fetchone()
        if initialized:
            return

        email = email_address(email)
        name = os.getenv("ORIGINAL_ACCOUNT_NAME", "").strip()
        password_hash = os.getenv("ORIGINAL_ACCOUNT_PASSWORD_HASH", "")
        if not 1 <= len(name) <= 40 or not re.fullmatch(r"[0-9a-f]{32}:[0-9a-f]{64}", password_hash):
            raise RuntimeError("原始账号的昵称或密码哈希配置有误。")

        legacy_owner = await (await conn.execute(
            "SELECT email FROM accounts WHERE workspace_id = 'default_chat' FOR UPDATE"
        )).fetchone()
        if legacy_owner and legacy_owner["email"] != email:
            raise RuntimeError("旧工作区已有其他账号，无法自动分配。")

        created = await (await conn.execute("""
            INSERT INTO accounts (id, workspace_id, email, name, password_hash, locale, is_original)
            VALUES (%s, 'default_chat', %s, %s, %s, 'zh-CN', TRUE)
            ON CONFLICT (email) DO NOTHING RETURNING id
        """, (uuid4().hex, email, name, password_hash))).fetchone()
        if created:
            return

        existing = await (await conn.execute(
            "SELECT id, workspace_id FROM accounts WHERE email = %s FOR UPDATE", (email,)
        )).fetchone()
        workspace_id = existing["workspace_id"]
        if workspace_id != "default_chat":
            await conn.execute("UPDATE threads SET workspace_id = %s WHERE workspace_id = 'default_chat'", (workspace_id,))
            attachments = await (await conn.execute("SELECT to_regclass('attachments') IS NOT NULL AS available")).fetchone()
            if attachments["available"]:
                await conn.execute("UPDATE attachments SET workspace_id = %s WHERE workspace_id = 'default_chat'", (workspace_id,))

        await conn.execute("UPDATE accounts SET name = %s, password_hash = %s, is_original = TRUE WHERE id = %s",
                           (name, password_hash, existing["id"]))
        await conn.execute("DELETE FROM account_sessions WHERE account_id = %s", (existing["id"],))
