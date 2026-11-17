import time
import httpx
import asyncio
from langchain_core.tools import tool
from gba_policy.chat.tool_results import SearchSource, SearchArtifact
from gba_policy.config import DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY

llm_base_url = DEEPSEEK_BASE_URL
llm_api_key = DEEPSEEK_API_KEY or "not-configured"

# 并发计数器
# 创建于被导入的时候，所有工具共享，避免每个工具实例都创建一个
DEEPSEEK_SEARCH_SEMAPHORE = asyncio.Semaphore(50)

# 动态导入全局 client，避免 main.py 和 tools.py 循环引用
def get_http_client() -> httpx.AsyncClient:
    from gba_policy.main import http_client
    if http_client is None:
        raise RuntimeError("全局 HTTP Client 未初始化，请检查 main.py 的 lifespan 配置。")
    return http_client

@tool(response_format="content_and_artifact")
async def deepseek_tools_web_search(query: str, count: int = 10) -> tuple[str, SearchArtifact]:
    """联网搜索，获取实时新闻、最新公开信息。直接调用 DeepSeek 官方搜索工具 API。"""

    start = time.monotonic() # 获取一个单调递增的时间戳（不受系统时间调拨影响），用来最后计算耗时 latency_ms
    url = f"{DEEPSEEK_BASE_URL}/v1/tools/search"
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "query": query,
        "count": count,
        # 日常搜索只取长摘要（summary），不取网页正文，防止数据过大
        "need_content": False
    }

    try:
        async with DEEPSEEK_SEARCH_SEMAPHORE:
            # 运行时安全地拿到全局连接池，并防止循环导入
            client = get_http_client()
            # 等“从借连接、发请求到收完 DeepSeek 响应的全过程
            resp = await client.post(url, headers=headers, json=payload)
            # raise_for_status() 是 HTTP 响应的“检查站”，状态码不对就直接抛异常，防止错误数据往下流
            resp.raise_for_status()
            # 把 JSON 格式的响应体解析成 Python 字典
            data = resp.json()

        results = data.get("results", [])
        # 这是列表推导式，把 results 里每条原始结果转成 SearchSource 对象，最终得到 sources 列表
        sources = [
            SearchSource(
                url=r["url"],
                title=r.get("title"),
                summary=r.get("summary")  # 直接拿长摘要喂给模型
            ) for r in results
        ]

        # 将结构化结果拼接成给 LLM 阅读的文本上下文
        content_parts = []
        # 在遍历结果的同时自动编号（从 1 开始），i 是编号，r 是元素
        for i, r in enumerate(results, 1):
            content_parts.append(f"[{i}] {r.get('title', '无标题')}\n{r.get('url')}\n{r.get('summary', '')}")
        content = "\n\n".join(content_parts) if content_parts else "未找到相关结果。"

        artifact = SearchArtifact(
            provider="deepseek_server", # 记得和 tool_results 里的定义保持一致
            query=query, # 把用户/模型传进来的原始搜索词原样记录
            execution_status="succeeded", # 执行状态。能走到这里说明请求没抛异常，固定为 "succeeded"
            evidence_status="found" if sources else "empty",
            sources=sources,
            latency_ms=int((time.monotonic() - start) * 1000),
        )
        return content, artifact

    except Exception as e:
        artifact = SearchArtifact(
            provider="deepseek_server",
            query=query,
            execution_status="failed",
            evidence_status="unknown",
            error_code=type(e).__name__,
            latency_ms=int((time.monotonic() - start) * 1000),
        )
        return "", artifact


@tool(response_format="content_and_artifact")
async def search_policy(query: str) -> tuple[str, SearchArtifact]:
    """检索粤港澳大湾区青年就业政策原文和官方办理指南。query 应包含城市或区县、毕业或就业阶段、补贴事项和申请主体；缺少决定性条件时向用户澄清。"""
    from gba_policy.services.rag import retrieve_policy

    start = time.monotonic()
    # 原来的 Qdrant/OpenAI SDK 是同步调用，放到工作线程，避免阻塞 FastAPI。
    # asyncio.to_thread是 Python 3.9 引入的内置函数，专门用来解决“在异步代码里调用同步阻塞函数”的问题
    # 把 retrieve_policy 函数和它的参数 query 打包，扔进一个后台线程池（Thread Pool）
    # 主线程（FastAPI 的事件循环）瞬间被释放，可以去处理其他人的请求
    # await 关键字的作用是：告诉主线程，“我在这里挂起，等后台那个线程执行完，再把结果给我”
    # 这里等待的是一个 Future 对象，当后台线程池里的任务完成时，会自动触发这个 Future 对象
    result = await asyncio.to_thread(retrieve_policy, query)
    return result["context"], SearchArtifact(
        provider="qdrant",
        query=query,
        execution_status="succeeded",
        evidence_status="found" if result["sources"] else "empty",
        sources=result["sources"],
        latency_ms=int((time.monotonic() - start) * 1000),
    )