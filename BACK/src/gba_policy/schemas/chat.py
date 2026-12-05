from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str = Field(..., min_length=1)
    workspace_id: str = Field("default_chat", min_length=1)
    query: str = Field("", max_length=5000)
    human_version_group_id: str | None = None
    human_version_num: int = Field(0, ge=0)
    assistant_version_group_id: str | None = None
    assistant_version_num: int = Field(0, ge=0)
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)
    draft_id: str | None = None
    model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"
    thinking: Literal["off", "low", "high", "max"] = "off"

    @model_validator(mode="after")
    def has_content(self):
        if not self.query.strip() and not self.attachment_ids:
            raise ValueError("请输入问题或添加附件。")
        return self


class ChatHistoryRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    limit: int = Field(20, ge=1, le=100)
    before: int | None = Field(None, ge=0)


class ThreadIdRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)


class RenameThreadRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1, max_length=100)


class PinThreadRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    pinned: bool


class EditResendRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    message_id: str = Field(..., min_length=1, description="active leaf 中被编辑 human 的物理 ID")
    new_content: str = Field(..., max_length=5000)


class RegenerateRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    message_id: str = Field(..., min_length=1, description="active leaf 中被重新生成 AI 的物理 ID")


class SwitchVersionRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    version_group_id: str = Field(..., min_length=1)
    branch_num: int = Field(..., ge=0)


