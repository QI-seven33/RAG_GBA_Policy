# exceptions.py
from api_exception import BaseExceptionCode


class CustomExceptionCode(BaseExceptionCode):
    # 基础服务错误
    INTERNAL_SERVER_ERROR = ("SRV-500", "服务内部错误", "服务暂时不可用，请稍后重试。")

    # 请求参数错误
    # 2026-11-17：service.py 的消息分支（编辑重发/重新生成）在校验 target_message_id、
    # 消息类型、空内容、版本组 ID 时都会引用本错误码，但此前类中并未定义，
    # 一旦进入这些分支会先抛 AttributeError（HTTP 500），而不是预期的 400。
    INVALID_ARGUMENT = ("REQ-400", "请求参数无效", "提交的目标消息或参数不合法，请刷新会话后重试。")

    # 会话相关错误 (对接前端必备)
    THREAD_NOT_FOUND = ("THR-404", "会话不存在", "指定的 thread_id 找不到对应的对话记录。")
    THREAD_DELETE_FAILED = ("THR-500", "会话删除失败", "删除对话记录时发生错误。")
    THREAD_HISTORY_FAILED = ("THR-501", "会话历史查询失败", "查询对话记录时发生错误。")

    # 工作区相关错误
    WORKSPACE_NOT_FOUND = ("WSP-404", "工作区不存在", "指定的 workspace_id 找不到对应的工作区。")
    WORKSPACE_INVALID = ("WSP-400", "工作区参数无效", "工作区名称、模式或目录路径无效。")
    # 2026-11-17 清理：原 WORKSPACE_DELETE_FAILED 全项目无任何引用，且当前不存在工作区删除入口，
    # 按代码审查结论移除。

    # LLM 及工具相关错误
    LLM_SERVICE_ERROR = ("LLM-503", "AI 服务不可用", "底层大模型服务暂时无法响应，请稍后再试。")
    TOOL_EXECUTION_FAILED = ("TOOL-500", "工具执行失败", "联网搜索等工具执行时发生错误。")

    # 你可以继续在这里添加更多业务错误
    # USER_NOT_FOUND = ("USR-404", "用户不存在", "该用户ID不存在。")
