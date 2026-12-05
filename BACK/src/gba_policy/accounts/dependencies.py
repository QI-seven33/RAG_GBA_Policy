# 它是整个后端的门卫 ——`require_user` 靠 Cookie 查出 “你是谁、你属于哪个工作区”（查不到就 401）
import re
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from gba_policy.accounts import store
from gba_policy.db.pg_store import get_pool

USER_COOKIE = "explore_session"
ADMIN_COOKIE = "explore_admin"
BRANCH_MARK = re.compile(r"_b\d+_")# **`re.compile(字符串)`** —— 把这条 “规则字符串” 编译成一个 `Pattern` 对象


async def require_user(request: Request) -> dict:
    token = request.cookies.get(USER_COOKIE)
    # 从请求头 `Cookie` 里找 `explore_session` 的值。浏览器发请求会自动带 Cookie，所以这里能拿到那串 43 字符的令牌。没有就返回 `None`，不会报错
    account = await store.session_account(token) if token else None
    if not account:
        raise HTTPException(401, "login_required")
    return account


async def require_admin(request: Request) -> None:
    token = request.cookies.get(ADMIN_COOKIE)
    if not token or not await store.admin_session(token):
        raise HTTPException(401, "admin_login_required")


User = Annotated[dict, Depends(require_user)]


async def authorize_thread(thread_id: str, workspace_id: str, *, allow_new: bool = False) -> str:
    # 把变量 `thread_id` 的值，按 `_b数字_` 这个规则切一刀，取前半段，存进新变量 `main_id`
    main_id = BRANCH_MARK.split(thread_id, maxsplit=1)[0]
    pool = await get_pool()
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT workspace_id FROM threads WHERE thread_id = %s", (main_id,)
        )).fetchone()
        # **查到了、是你的，那就判断你传的是主 ID 还是分支 ID**
        if row and row["workspace_id"] == workspace_id:
            if main_id == thread_id:
                return main_id
            if allow_new:
                branch = await (await conn.execute("""
                    SELECT 1 FROM message_versions WHERE thread_id = %s AND hidden_thread_id = %s
                """, (main_id, thread_id))).fetchone()
                if branch:
                    return main_id
        # **查不到、不是你的、允许创建新线程，那就返回主 ID**
        if allow_new and not row and main_id == thread_id:
            return main_id
    raise HTTPException(404, "thread_missing")
