"""覆盖模型请求隔离、思考工具协议与实际 token 统计，不访问付费 API。"""
import asyncio
import pytest
from pydantic import ValidationError
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from gba_policy.chat.model_options import configured_model, current_options, set_options, reset_options, context_usage
from gba_policy.schemas.chat import ChatRequest


@pytest.mark.asyncio
async def test_settings_are_isolated_between_concurrent_requests():
    async def one(model, thinking):
        token = set_options(model, thinking)
        try:
            await asyncio.sleep(0)
            assert current_options() == (model, thinking)
        finally:
            reset_options(token)
    await asyncio.gather(one("deepseek-flash", "off"), one("deepseek-v4-pro", "max"))
    assert current_options() == ("deepseek-flash", "off")


@pytest.mark.parametrize("model", ["deepseek-flash", "deepseek-v4-pro"])
@pytest.mark.parametrize("thinking", ["off", "low", "high", "max"])
def test_payload_uses_selected_model_and_official_effort(model, thinking):
    selected = configured_model(model, thinking)
    payload = selected._get_request_payload([HumanMessage(content="测试")])
    assert payload["model"] == model
    assert payload["extra_body"]["thinking"]["type"] == ("disabled" if thinking == "off" else "enabled")
    assert payload.get("reasoning_effort") == (None if thinking == "off" else thinking)
    assert selected.stream_usage is True


def test_streamed_reasoning_survives_tool_round_and_nonstream_response():
    selected = configured_model("deepseek-v4-pro", "low")
    chunk = selected._convert_chunk_to_generation_chunk({"choices": [{"delta": {"role": "assistant", "reasoning_content": "核对依据"}}]}, AIMessageChunk, None)
    assert chunk.message.additional_kwargs["reasoning_content"] == "核对依据"
    ai = AIMessage(content="", additional_kwargs=chunk.message.additional_kwargs,
                   tool_calls=[{"name": "search_policy", "id": "call-1", "args": {"query": "广州"}}])
    payload = selected._get_request_payload([HumanMessage(content="问题"), ai, ToolMessage(content="条款", tool_call_id="call-1")])
    assert payload["messages"][1]["reasoning_content"] == "核对依据"
    old = selected._get_request_payload([AIMessage(content="旧的非思考回答")])
    assert old["messages"][0]["reasoning_content"] == ""
    result = selected._create_chat_result({"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "回答", "reasoning_content": "过程"}}]})
    assert result.generations[0].message.additional_kwargs["reasoning_content"] == "过程"


def test_usage_comes_from_api_and_does_not_invent_missing_counts():
    assert context_usage(AIMessage(content="回答"), "deepseek-flash") is None
    message = AIMessage(content="回答", usage_metadata={"input_tokens": 123, "output_tokens": 27, "total_tokens": 150})
    usage = context_usage(message, "deepseek-v4-pro")
    assert usage["usedTokens"] == 150
    assert usage["limitTokens"] == 1_000_000
    assert usage["source"] == "api"
    with pytest.raises(ValidationError):
        ChatRequest(thread_id="test", query="问题", model="wrong-model")
    with pytest.raises(ValidationError):
        ChatRequest(thread_id="test", query="问题", thinking="medium")


@pytest.mark.asyncio
async def test_pro_image_does_not_send_unsupported_file_blocks(monkeypatch):
    from gba_policy.attachments.context import model_messages
    token = set_options("deepseek-v4-pro", "off")
    try:
        message = HumanMessage(content="看图片", additional_kwargs={"attachments": [{"id": "image-1", "name": "测试.png", "pageCount": 1, "kind": "image"}]})
        converted = (await model_messages([message]))[0]
        assert not any(part.get("type") == "file" for part in converted.content)
        assert "不支持图片" in str(converted.content)
        assert message.content == "看图片"
    finally:
        reset_options(token)
