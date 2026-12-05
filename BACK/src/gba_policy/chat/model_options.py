"""本次问答的模型设置；使用 ContextVar 隔离并发请求，不改全局模型。"""
# 用 ContextVar 给每个并发请求单独存模型 + 思考强度，不污染全局；封装模型实例、思考开关、token 统计，给 agent 中间件绑定
from contextvars import ContextVar
from contextlib import contextmanager
from functools import lru_cache
from langchain.agents.middleware import wrap_model_call
from gba_policy.config import DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY

MODEL_NAMES = {"deepseek-flash": "DeepSeek-V4.1-Flash", "deepseek-v4-pro": "DeepSeek-V4-Pro"}
CONTEXT_LIMIT = 1_000_000
# ContextVar = 协程局部变量，专门给 async 代码用，同一个全局变量名，不同协程能存各自独立的值，不会互相串
_options = ContextVar("chat_model_options", default=("deepseek-flash", "off"))
_request_key: ContextVar[str | None] = ContextVar("deepseek_request_key", default=None)


@contextmanager
def use_request_credentials(key: str):
    token = _request_key.set(key)
    try:
        yield
    finally:
        _request_key.reset(token)


def deepseek_credentials() -> tuple[str, str]:
    key = _request_key.get()
    if key is not None:
        return "https://api.deepseek.com", key
    return DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY


def current_options():
    return _options.get()


def set_options(model_id, thinking):
    if model_id not in MODEL_NAMES or thinking not in {"off", "low", "high", "max"}:
        raise ValueError("不支持的模型或思考强度")
    return _options.set((model_id, thinking))


def reset_options(token):
    _options.reset(token)


@lru_cache(maxsize=8)
def configured_model(model_id, thinking):
    from gba_policy.chat.llm import model
    extra_body = {**(model.extra_body or {}), "thinking": {"type": "disabled" if thinking == "off" else "enabled"}}
    return model.model_copy(update={"model_name": model_id, "reasoning_effort": None if thinking == "off" else thinking,
                                    "extra_body": extra_body, "stream_usage": True, "use_responses_api": False})


def request_model():
    model_id, thinking = current_options()
    if _request_key.get() is None:
        return configured_model(model_id, thinking)
    from gba_policy.attachments.deepseek_adapter import DeepSeekChatOpenAI
    base_url, key = deepseek_credentials()
    return DeepSeekChatOpenAI(
        model=model_id, base_url=base_url, api_key=key,
        reasoning_effort=None if thinking == "off" else thinking,
        extra_body={"thinking": {"type": "disabled" if thinking == "off" else "enabled"}},
        stream_usage=True, use_responses_api=False,
    )


@wrap_model_call
async def select_request_model(request, handler):
    # `request.override(model=这个模型)`：复制一份调用请求，把模型替换成这个
    return await handler(request.override(model=request_model()))

# 从模型返回消息里兼容两种位置提取token用量，整理成标准化token统计对象，取不到则返回None。
def context_usage(message, model_id):
    # 尝试读取message的usage_metadata属性，不存在就置为空字典。
    # **usage_metadata** LangChain 新版标准字段，直接存 token 消耗：`{"input_tokens": 10, "output_tokens": 20}`
    usage = getattr(message, "usage_metadata", None) or {}
    if not usage:
        # 如果前面没拿到用量数据，就去response_metadata里拿token_usage，没有prompt_tokens就直接返回None。
        # **response_metadata** 模型原始返回的元信息字典，里面放底层接口原生返回内容， 里面的 **token_usage** 是旧版存放 token 消耗的地方，结构：`{"prompt_tokens":10, "completion_tokens":20}`
        raw = (getattr(message, "response_metadata", None) or {}).get("token_usage") or {}
        if "prompt_tokens" not in raw:
            return None
        usage = {"input_tokens": raw.get("prompt_tokens", 0), "output_tokens": raw.get("completion_tokens", 0)}
    input_tokens = int(usage.get("input_tokens", 0))
    output_tokens = int(usage.get("output_tokens", 0))
    return {"inputTokens": input_tokens, "outputTokens": output_tokens,
            "usedTokens": input_tokens + output_tokens, "limitTokens": CONTEXT_LIMIT,
            "model": model_id, "source": "api"}
