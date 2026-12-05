# **账号系统唯一的数据库层 —— 注册、登录、会话、资料、Key、后台增删改要用的所有 SQL 都集中在这个文件里，业务代码只调这里的函数，不自己写 SQL。**
import asyncio
import base64
import secrets
from uuid import uuid4

from fastapi import HTTPException
from psycopg.errors import UniqueViolation

from gba_policy.accounts.security import account_secret, email_code_digest, password_digest, password_matches, token_digest
from gba_policy.db.pg_store import get_pool

PROFILE = "id, workspace_id, email, name, locale, avatar, api_key IS NOT NULL AS has_api_key, is_original, created_at"
USER_SESSION_HOURS = 24 * 14
ADMIN_SESSION_HOURS = 8


async def init_accounts(pool) -> None:
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL UNIQUE REFERENCES workspaces(workspace_id),
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                name TEXT NOT NULL,
                locale TEXT NOT NULL CHECK (locale IN ('zh-CN', 'zh-HK', 'en')),
                avatar BYTEA,
                api_key BYTEA,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS account_sessions (
                token_hash TEXT PRIMARY KEY,
                account_id TEXT REFERENCES accounts(id) ON DELETE CASCADE,
                expires_at TIMESTAMPTZ NOT NULL
            );
            CREATE INDEX IF NOT EXISTS account_sessions_owner ON account_sessions (account_id);
            ALTER TABLE accounts ADD COLUMN IF NOT EXISTS is_original BOOLEAN NOT NULL DEFAULT FALSE;
            CREATE UNIQUE INDEX IF NOT EXISTS accounts_one_original ON accounts (is_original) WHERE is_original;
            CREATE TABLE IF NOT EXISTS registration_codes (
                email TEXT PRIMARY KEY,
                code_hash TEXT NOT NULL,
                sender_ip TEXT NOT NULL,
                sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                attempts INTEGER NOT NULL DEFAULT 0
            );
        """)


def public_profile(row: dict) -> dict:
    profile = dict(row)
    avatar = profile.pop("avatar", None)
    profile["avatar"] = f"data:image/webp;base64,{base64.b64encode(avatar).decode()}" if avatar else None
    return profile


async def claim_code(email: str, code: str, ip: str) -> str:
    digest = email_code_digest(email, code)
    pool = await get_pool()
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (ip,))
        await conn.execute("DELETE FROM registration_codes WHERE sent_at < NOW() - INTERVAL '1 day'")
        recent = await (await conn.execute("""
            SELECT COUNT(*) AS total FROM registration_codes
            WHERE sender_ip = %s AND sent_at > NOW() - INTERVAL '10 minutes'
        """, (ip,))).fetchone()
        if recent["total"] >= 10:
            raise HTTPException(429, "code_rate_limit")
        row = await (await conn.execute("""
            INSERT INTO registration_codes (email, code_hash, sender_ip)
            VALUES (%s, %s, %s)
            ON CONFLICT (email) DO UPDATE
            SET code_hash = EXCLUDED.code_hash, sender_ip = EXCLUDED.sender_ip, sent_at = NOW(), attempts = 0
            WHERE registration_codes.sent_at <= NOW() - INTERVAL '1 minute'
            RETURNING email
        """, (email, digest, ip))).fetchone()
        if not row:
            raise HTTPException(429, "code_rate_limit")
    return digest


async def discard_code(email: str, digest: str) -> None:
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute("DELETE FROM registration_codes WHERE email = %s AND code_hash = %s", (email, digest))


async def register(email: str, name: str, password: str, code: str, locale: str) -> str:
    digest = email_code_digest(email, code)
    saved_password = await asyncio.to_thread(password_digest, password)
    account_id = uuid4().hex
    workspace_id = f"account_{account_id}"
    pool = await get_pool()
    try:
        async with pool.connection() as conn, conn.transaction():
            row = await (await conn.execute("""
                UPDATE registration_codes SET attempts = attempts + 1
                WHERE email = %s AND attempts < 5 AND sent_at > NOW() - INTERVAL '10 minutes'
                RETURNING code_hash
            """, (email,))).fetchone()
            verified = row is not None and secrets.compare_digest(row["code_hash"], digest)
            if verified:
                await conn.execute("INSERT INTO workspaces (workspace_id, name, mode) VALUES (%s, %s, 'chat')",
                                   (workspace_id, "青年就业政策问答"))
                await conn.execute("""
                    INSERT INTO accounts (id, workspace_id, email, password_hash, name, locale)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (account_id, workspace_id, email, saved_password, name, locale))
                await conn.execute("DELETE FROM registration_codes WHERE email = %s", (email,))
    except UniqueViolation:
        raise HTTPException(409, "email_in_use") from None
    if not verified:
        raise HTTPException(400, "invalid_code")
    return account_id


async def authenticate(email: str, password: str) -> str:
    pool = await get_pool()
    async with pool.connection() as conn:
        row = await (await conn.execute("SELECT id, password_hash FROM accounts WHERE email = %s", (email,))).fetchone()
    if not await asyncio.to_thread(password_matches, password, row["password_hash"] if row else None):
        raise HTTPException(401, "invalid_login")
    return row["id"]


async def create_session(account_id: str | None, hours: int) -> str:
    token = secrets.token_urlsafe(32)
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute("DELETE FROM account_sessions WHERE expires_at <= NOW()")
        await conn.execute("""
            INSERT INTO account_sessions (token_hash, account_id, expires_at)
            VALUES (%s, %s, NOW() + %s * INTERVAL '1 hour')
        """, (token_digest(token), account_id, hours))
    return token


async def delete_session(token: str | None, *, admin: bool) -> None:
    if token:
        pool = await get_pool()
        async with pool.connection() as conn:
            await conn.execute("DELETE FROM account_sessions WHERE token_hash = %s AND (account_id IS NULL) = %s",
                               (token_digest(token), admin))


async def session_account(token: str) -> dict | None:
    pool = await get_pool()
    async with pool.connection() as conn:
        return await (await conn.execute("""
            SELECT a.id, a.workspace_id, a.api_key IS NOT NULL AS has_api_key
            FROM account_sessions s JOIN accounts a ON a.id = s.account_id
            WHERE s.token_hash = %s AND s.expires_at > NOW()
        """, (token_digest(token),))).fetchone()


async def admin_session(token: str) -> bool:
    pool = await get_pool()
    async with pool.connection() as conn:
        row = await (await conn.execute("""
            SELECT 1 FROM account_sessions WHERE token_hash = %s AND account_id IS NULL AND expires_at > NOW()
        """, (token_digest(token),))).fetchone()
        return row is not None


async def get_profile(account_id: str) -> dict:
    pool = await get_pool()
    async with pool.connection() as conn:
        row = await (await conn.execute(f"SELECT {PROFILE} FROM accounts WHERE id = %s", (account_id,))).fetchone()
    if not row:
        raise HTTPException(404, "account_missing")
    return public_profile(row)


async def update_profile(account_id: str, name: str, locale: str) -> dict:
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute("UPDATE accounts SET name = %s, locale = %s WHERE id = %s", (name, locale, account_id))
    return await get_profile(account_id)


async def set_avatar(account_id: str, avatar: bytes | None) -> dict:
    pool = await get_pool()
    async with pool.connection() as conn:
        await conn.execute("UPDATE accounts SET avatar = %s WHERE id = %s", (avatar, account_id))
    return await get_profile(account_id)


async def set_api_key(account_id: str, key: str | None) -> dict:
    pool = await get_pool()
    async with pool.connection() as conn:
        if key is None:
            await conn.execute("UPDATE accounts SET api_key = NULL WHERE id = %s", (account_id,))
        else:
            await conn.execute("UPDATE accounts SET api_key = pgp_sym_encrypt(%s, %s, 'cipher-algo=aes256') WHERE id = %s",
                               (key, account_secret(), account_id))
    return await get_profile(account_id)


async def load_api_key(account: dict) -> str:
    if not account["has_api_key"]:
        raise HTTPException(409, "api_key_required")
    pool = await get_pool()
    async with pool.connection() as conn:
        row = await (await conn.execute("SELECT pgp_sym_decrypt(api_key, %s) AS key FROM accounts WHERE id = %s",
                                       (account_secret(), account["id"]))).fetchone()
    if not row or not row["key"]:
        raise HTTPException(409, "api_key_required")
    return row["key"]


async def list_accounts() -> list[dict]:
    pool = await get_pool()
    async with pool.connection() as conn:
        rows = await (await conn.execute("""
            SELECT id, workspace_id, name, email, locale, api_key IS NOT NULL AS has_api_key, is_original, created_at
            FROM accounts ORDER BY created_at DESC
        """)).fetchall()
    return [public_profile(row) for row in rows]


async def admin_update(account_id: str, email: str, name: str, locale: str, password: str | None) -> dict:
    saved = await asyncio.to_thread(password_digest, password) if password else None
    pool = await get_pool()
    try:
        async with pool.connection() as conn, conn.transaction():
            await conn.execute("""
                UPDATE accounts SET email = %s, name = %s, locale = %s,
                    password_hash = COALESCE(%s, password_hash) WHERE id = %s
            """, (email, name, locale, saved, account_id))
            if saved:
                await conn.execute("DELETE FROM account_sessions WHERE account_id = %s", (account_id,))
    except UniqueViolation:
        raise HTTPException(409, "email_in_use") from None
    return await get_profile(account_id)


async def delete_account(account_id: str) -> None:
    pool = await get_pool()
    async with pool.connection() as conn:
        result = await conn.execute("DELETE FROM accounts WHERE id = %s AND NOT is_original", (account_id,))
        if result.rowcount:
            return
        original = await (await conn.execute("SELECT 1 FROM accounts WHERE id = %s AND is_original", (account_id,))).fetchone()
        if original:
            raise HTTPException(409, "original_account_protected")
        raise HTTPException(404, "account_missing")
