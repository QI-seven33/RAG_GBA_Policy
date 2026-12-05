import os
import httpx
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api_exception import register_exception_handlers
from gba_policy.api.chat import router
from gba_policy.api.attachments import router as attachments_router
from gba_policy.api.accounts import admin as admin_router, router as accounts_router
from gba_policy.config import CORS_ORIGINS
from gba_policy.chat.service import init_agent_service, shutdown_agent_service

# 1. 定义全局单例变量（声明在外，供其他模块 import）
# 连接池单例，确保全局只有一个 HTTP 连接池
http_client: httpx.AsyncClient | None = None


# 2. 优雅的生命周期管理（所有初始化在 yield 前，所有销毁在 finally）

# asynccontextmanager把一个异步生成器函数，包装成异步上下文管理器。
@asynccontextmanager
async def lifespan(app: FastAPI):
    global http_client

    # 2.1 初始化全局 HTTP 连接池（带超时和连接数限制）
    limits = httpx.Limits(max_connections=100, max_keepalive_connections=20)# 这个连接池同一时刻最多允许 100 条 TCP 连接 其中允许20条空闲连接被保留复用
    timeout = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)
    http_client = httpx.AsyncClient(limits=limits, timeout=timeout)

    # 2.2 初始化 Agent 服务（内部包含 PG / Qdrant 连接池等）
    # 调用 chat/service.py 中的 init_agent_service 初始化 Agent 服务，会创建数据库连接池
    await init_agent_service()
    from gba_policy.attachments.store import cleanup_drafts

    async def sweep_drafts():
        while True:
            await asyncio.sleep(3600)
            try:
                # 调用 attachments/store.py 中的 cleanup_drafts 清理草稿附件
                await cleanup_drafts()
            except Exception:
                import logging
                logging.getLogger(__name__).exception("清理草稿附件失败")
    attachment_sweeper = asyncio.create_task(sweep_drafts())

    try:
        # 交出控制权，应用开始接收请求
        yield
    finally:
        attachment_sweeper.cancel()
        from contextlib import suppress
        with suppress(asyncio.CancelledError):
            await attachment_sweeper
        # ========== 【关闭阶段】 ==========
        # 注意：这里所有的关闭操作应该尽量互相独立，单个失败不影响其他资源释放
        try:
            if http_client:
                await http_client.aclose()
                http_client = None
        except Exception as e:
            print(f"关闭 HTTP Client 失败: {e}")

        try:
            # 调用 chat/service.py 中的 shutdown_agent_service 关闭 Agent 服务，会关闭内部数据库连接
            await shutdown_agent_service()  # 关闭内部数据库连接
        except Exception as e:
            print(f"关闭 Agent Service 失败: {e}")

        try:
            # 只保留 RAG 的清理，删掉旧的 ds_client
            from gba_policy.services.rag import close_rag_clients
            # 同步方法放线程池，防止阻塞事件循环
            # 调用 services/rag.py 中的 close_rag_clients 关闭 RAG 客户端
            await asyncio.to_thread(close_rag_clients)
        except Exception as e:
            print(f"清理 RAG 客户端失败: {e}")


app = FastAPI(title="粤港澳大湾区青年就业政策智能问答系统", lifespan=lifespan)
# 把"程序出错时返回什么 JSON"注册到 app 上
register_exception_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(attachments_router)
app.include_router(accounts_router)
app.include_router(admin_router)


@app.get("/health", tags=["health"])
async def health():
    # 健康检查逻辑保持不变，你原来的就很好
    from gba_policy.db.pg_store import get_pool
    from gba_policy.services.rag import qdrant
    from gba_policy.config import COLLECTION_NAME

    try:
        pool = await get_pool()
        async with pool.connection() as connection:
            await connection.execute("SELECT 1")
    except Exception:
        return JSONResponse(status_code=503,
                            content={"status": "degraded", "postgres": "unavailable", "qdrant": "unknown"})

    try:
        collections = await asyncio.to_thread(qdrant.get_collections)
        names = [item.name for item in collections.collections]
    except Exception:
        return JSONResponse(status_code=503, content={"status": "degraded", "postgres": "ok", "qdrant": "unavailable"})

    return {"status": "ok", "postgres": "ok", "qdrant": "ok", "policy_collection_exists": COLLECTION_NAME in names}


def run():
    import uvicorn
    # 保留你优秀的 Windows 适配逻辑
    if os.name == "nt":
        from asyncio import SelectorEventLoop
        with asyncio.Runner(loop_factory=SelectorEventLoop) as runner:
            runner.run(uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8000)).serve())
    else:
        uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    run()
