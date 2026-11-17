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
        for message in payload.get("messages", []):
            content = message.get("content")
            # isinstance(对象, 类型) 是 Python 内置函数，判断“这个对象是不是这个类型（或它的子类）”，返回 True / False
            if not isinstance(content, list):
                continue
            for index, block in enumerate(content):
                if block.get("type") == "file" and isinstance(block.get("file"), dict):
                    content[index] = {"type": "file", **block["file"]}
        return payload
