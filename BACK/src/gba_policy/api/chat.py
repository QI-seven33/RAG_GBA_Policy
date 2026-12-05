# api.py
import json
import asyncio
import logging
from contextlib import aclosing

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from api_exception import ResponseModel, APIException
from gba_policy.accounts import store as accounts
from gba_policy.accounts.dependencies import User, authorize_thread
from gba_policy.chat.model_options import use_request_credentials
from gba_policy.chat.service import (
    chat_stream,
    delete_conversation_thread,
    get_conversation_messages_paginated,
    rename_conversation,
    set_conversation_pinned,
    list_conversations,
    create_version_branch,
    get_message_versions,
    switch_active_version,
    get_messages_from_thread,
    _get_active_leaf_thread,
    search_conversations,
    get_workspace,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    force=True,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])
from gba_policy.schemas.chat import (
    ChatRequest, ChatHistoryRequest, ThreadIdRequest, RenameThreadRequest,
    PinThreadRequest, EditResendRequest, RegenerateRequest, SwitchVersionRequest,
)


# ─────────────────────────────────────────────────────────────
# 请求模型
# ─────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────
# 对话
# ─────────────────────────────────────────────────────────────

# @app.post("/api/chat")
# async def chat(req: ChatRequest):
#     res = await chat_invoke(req.query, req.thread_id)
#     return ResponseModel(
#         data={"thread_id": req.thread_id, "reply": res["messages"][-1].content},
#         message="对话成功",
#     )


@router.post("/api/chat/stream")
async def chat_sse(req: ChatRequest, request: Request, user: User):
    """
    流式对话。
    前端传的 thread_id 是「当前 active leaf thread」。
    如果前端不知道 active leaf，可以传主 thread id，
    这里会通过 _get_active_leaf_thread 解析。
    """
    # 在开始流式响应前检查工作区，让无效请求得到真实 HTTP 错误码。
    workspace_id = user["workspace_id"]
    main_thread = await authorize_thread(req.thread_id, workspace_id, allow_new=True)
    api_key = await accounts.load_api_key(user)

    # 在 SSE 开始前校验附件，错误会作为 HTTP 状态码返回。
    if req.attachment_ids:
        from gba_policy.attachments.store import validate_refs
        await validate_refs(req.attachment_ids, workspace_id, main_thread, req.draft_id)

    # 解析真正的执行 thread：如果传的是主 thread，用 active leaf 覆盖
    # 寻找活跃会话
    async def resolve_leaf():
        return await _get_active_leaf_thread(req.thread_id)

    async def sse_generator():
        try:
            leaf = await resolve_leaf()
            # 调用 chat_stream 函数，生成流式事件
            stream = chat_stream(
                req.query,
                leaf,
                workspace_id=workspace_id,
                human_version_group_id=req.human_version_group_id,
                human_version_num=req.human_version_num,
                assistant_version_group_id=req.assistant_version_group_id,
                assistant_version_num=req.assistant_version_num,
                attachment_ids=req.attachment_ids,
                draft_id=req.draft_id,
                model_id=req.model,
                thinking=req.thinking,
            )
            with use_request_credentials(api_key):
                async with aclosing(stream):
                    async for evt in stream:
                        if await request.is_disconnected():
                            logger.info(f"客户端断开，停止生成: thread_id={leaf}")
                            break
                        # 把前面拿到的事件字典序列化成 JSON 字符串，准备发给客户端（通常是 SSE 帧）
                        payload = json.dumps(evt, ensure_ascii=False)
                        event_name = {
                            "text": "message",
                            "reasoning": "reasoning",
                            "tool_call": "tool_call",
                            "tool_result": "tool_result",
                            "runtime": "runtime",
                        }[evt["type"]]
                        yield f"event: {event_name}\ndata: {payload}\n\n"
            yield "event: done\ndata: [DONE]\n\n"
        except asyncio.CancelledError:
            raise
        except APIException as e:
            logger.warning(f"SSE 业务异常: {e.message}")
            yield f"event: error\ndata: {e.message}\n\n"
            yield "event: done\ndata: [DONE]\n\n"
        except Exception:
            logger.exception("SSE 流式对话发生未知异常")
            yield "event: error\ndata: 服务暂时不可用，请稍后重试\n\n"
            yield "event: done\ndata: [DONE]\n\n"
    # 这是 FastAPI 返回一个 SSE（Server-Sent Events）流式响应的标准写法。
    # 作用是把 sse_generator() 产出的数据边生成边推给客户端，而不是等全部生成完再一次性返回
    return StreamingResponse(
        sse_generator(), # 调用 sse_generator() 异步生成器，逐条 yield 数据
        media_type="text/event-stream",  #  SSE 的 MIME 类型
        headers={
            "Cache-Control": "no-cache", # 禁止缓存
            "X-Accel-Buffering": "no", # 禁用 Nginx 缓冲
        },
    )


# ─────────────────────────────────────────────────────────────
# 历史
# ─────────────────────────────────────────────────────────────

@router.post("/api/chat/history")
async def get_history(req: ChatHistoryRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    # 调用 get_conversation_messages_paginated 获取指定会话当前 active leaf 的分页消息列表 并计算返回消息的条数
    result = await get_conversation_messages_paginated(
        req.thread_id, req.limit, req.before
    )
    return ResponseModel(
        data={
            "thread_id": req.thread_id,
            "messages": result["messages"],
            "has_more": result["has_more"],
            "next_cursor": result["next_cursor"],
            "total": result["total"],
            "active_leaf_thread_id": result["active_leaf_thread_id"],
        },
        message="获取历史成功",
    )


# ─────────────────────────────────────────────────────────────
# 会话 CRUD
# ─────────────────────────────────────────────────────────────

@router.delete("/api/chat/thread")
async def delete_thread(req: ThreadIdRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    # 删除主会话：删主 thread、所有 hidden thread 的检查点、版本表记录、主会话元数据
    await delete_conversation_thread(req.thread_id)
    return ResponseModel(data={"thread_id": req.thread_id}, message="会话删除成功")


@router.get("/api/chat/threads")
async def list_threads(user: User):
    # 查询指定工作区的会话，按最近活跃排序。
    threads = await list_conversations(user["workspace_id"])
    return ResponseModel(data={"threads": threads}, message="获取会话列表成功")


@router.patch("/api/chat/thread/title")
async def rename_thread(req: RenameThreadRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    # 重命名会话标题
    await rename_conversation(req.thread_id, req.title)
    return ResponseModel(
        data={"thread_id": req.thread_id, "title": req.title}, message="重命名成功"
    )


@router.patch("/api/chat/thread/pin")
async def pin_thread(req: PinThreadRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    # 置顶会话
    await set_conversation_pinned(req.thread_id, req.pinned)
    return ResponseModel(
        data={"thread_id": req.thread_id, "pinned": req.pinned},
        message="置顶状态已更新",
    )


@router.post("/api/chat/stop")
async def stop_chat(req: ThreadIdRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    from gba_policy.chat.service import _active_tasks
    # 读主会话当前活跃的 leaf thread_id。没有记录或为 NULL 时，返回主 thread 自己
    leaf = await _get_active_leaf_thread(req.thread_id)
    task = _active_tasks.get(leaf) # 用 leaf 当键去字典里查 查到的 asyncio.Task；查不到返回 None
    # 确认任务存在且还在运行中，才取消
    if task and not task.done():
        # task.cancel() 发取消信号，不是立刻杀死
        task.cancel()
        # 返回 stopped: True，前端据此把"生成中"UI 切回"已停止"
        return ResponseModel(data={"stopped": True}, message="已停止")
    return ResponseModel(data={"stopped": False}, message="无活跃任务")


# ─────────────────────────────────────────────────────────────
# 版本分支
# ─────────────────────────────────────────────────────────────

@router.post("/api/chat/edit-resend")
async def edit_resend(req: EditResendRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    await accounts.load_api_key(user)
    # 调用 从当前 active leaf thread 分叉一个新分支
    result = await create_version_branch(
        thread_id=req.thread_id,
        target_message_id=req.message_id, # # 用户点的那条消息的物理 ID
        new_content=req.new_content, # # 用户改后的新内容
        kind="edit",
    )
    return ResponseModel(
        data={
            "query": result["query"],
            "attachments": result.get("attachments", []),
            "exec_thread_id": result["thread_id"],
            "branch_num": result["branch_num"],
            "version_group_id": result["version_group_id"],
            "human_version_group_id": result["human_version_group_id"],
            "human_version_num": result["human_version_num"],
            "assistant_version_group_id": result["assistant_version_group_id"],
            "assistant_version_num": result["assistant_version_num"],
        },
        message="已创建新版本",
    )


@router.post("/api/chat/regenerate")
async def regenerate(req: RegenerateRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    await accounts.load_api_key(user)
    # 重新生成
    result = await create_version_branch(
        thread_id=req.thread_id,
        target_message_id=req.message_id,
        new_content=None,
        kind="regenerate",
    )
    return ResponseModel(
        data={
            "query": result["query"],
            "attachments": result.get("attachments", []),
            "exec_thread_id": result["thread_id"],
            "branch_num": result["branch_num"],
            "version_group_id": result["version_group_id"],
            "human_version_group_id": result["human_version_group_id"],
            "human_version_num": result["human_version_num"],
            "assistant_version_group_id": result["assistant_version_group_id"],
            "assistant_version_num": result["assistant_version_num"],
        },
        message="已创建新版本",
    )


@router.get("/api/chat/thread/{thread_id}/versions")
async def get_versions(thread_id: str, user: User):
    await authorize_thread(thread_id, user["workspace_id"])
    """
    返回该会话所有版本的映射：
    { version_group_id: [ {branch_num, hidden_thread_id, kind}, ... ] }
    """
    versions = await get_message_versions(thread_id)
    return ResponseModel(
        data={"thread_id": thread_id, "versions": versions},
        message="获取版本信息成功",
    )


@router.post("/api/chat/version/switch")
async def switch_version(req: SwitchVersionRequest, user: User):
    await authorize_thread(req.thread_id, user["workspace_id"])
    hidden = await switch_active_version(
        req.thread_id, req.version_group_id, req.branch_num
    )
    messages = await get_messages_from_thread(hidden)
    return ResponseModel(
        data={
            "thread_id": req.thread_id,
            "version_group_id": req.version_group_id,
            "branch_num": req.branch_num,
            "hidden_thread_id": hidden,
            "messages": messages,
        },
        message="版本切换成功",
    )

@router.get("/api/chat/threads/search")
async def search_threads(user: User, q: str = ""):
    # 按标题模糊搜索会话。q 为空时返回全部，方便前端统一调用
    threads = await search_conversations(user["workspace_id"], q)
    return ResponseModel(data={"threads": threads}, message="搜索成功")


# ─────────────────────────────────────────────────────────────
# 工作区
# ─────────────────────────────────────────────────────────────

@router.get("/api/workspaces")
async def list_workspaces_route(user: User):
    # 仅查询保留的 Chat 工作区；原 work 模式说明已完整归档。
    workspaces = [await get_workspace(user["workspace_id"])]
    return ResponseModel(data={"workspaces": workspaces}, message="获取工作区成功")


