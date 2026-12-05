"""DeepSeek 的图片 file 内容块与 OpenAI 的嵌套 file 格式存在差异。"""

from langchain_openai import ChatOpenAI

# 遍历 payload 里每条消息的 content 列表，
# 找到嵌套格式的       {"type":"file","file":{"file_id":"..."}}，
# 用字典解包拍平成      {"type":"file","file_id":"..."}，
# 原地替换。只改即将发出的 JSON，不改 LangChain 消息对象。
class DeepSeekChatOpenAI(ChatOpenAI):
    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        # super() 返回一个“代理对象”，让你调用父类的方法
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        originals = self._convert_input(input_).to_messages()
        for original, message in zip(originals, payload.get("messages", [])):
            if original.type == "ai":
                reasoning = original.additional_kwargs.get("reasoning_content")
                thinking = (payload.get("extra_body") or {}).get("thinking") or {}
                if reasoning is not None or thinking.get("type") == "enabled":
                    message["reasoning_content"] = reasoning or ""
        for message in payload.get("messages", []):
            content = message.get("content")
            # isinstance(对象, 类型) 是 Python 内置函数，判断“这个对象是不是这个类型（或它的子类）”，返回 True / False
            if not isinstance(content, list):
                continue
            for index, block in enumerate(content):
                if block.get("type") == "file" and isinstance(block.get("file"), dict):
                    content[index] = {"type": "file", **block["file"]}
        return payload

    # 调用父类方法生成对话结果，从原始接口返回数据里提取`reasoning_content`思考内容，挂载到消息的附加参数里保存。
    def _create_chat_result(self, response, generation_info=None):
        result = super()._create_chat_result(response, generation_info)
        raw = response if isinstance(response, dict) else response.model_dump()
        for generation, choice in zip(result.generations, raw.get("choices", [])):
            reasoning = choice.get("message", {}).get("reasoning_content")
            if reasoning is not None:
                generation.message.additional_kwargs["reasoning_content"] = reasoning
        return result

    # 调用父类处理流式分片，从流分片的 delta 里取出思考内容，同样放进消息附加参数，用来支持流式输出思考过程。
    def _convert_chunk_to_generation_chunk(self, chunk, default_chunk_class, base_generation_info):
        result = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
        choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices", [])
        if result and choices:
            reasoning = (choices[0].get("delta") or {}).get("reasoning_content")
            if reasoning is not None:
                result.message.additional_kwargs["reasoning_content"] = reasoning
        return result
