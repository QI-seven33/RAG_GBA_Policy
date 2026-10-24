from pydantic import BaseModel, Field, ConfigDict

class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str = Field(..., min_length=1)
    workspace_id: str = Field("default_chat", min_length=1)
    query: str = Field(..., min_length=1, max_length=5000)
    human_version_group_id: str | None = None
    human_version_num: int = Field(0, ge=0)
    assistant_version_group_id: str | None = None
    assistant_version_num: int = Field(0, ge=0)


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
    new_content: str = Field(..., min_length=1, max_length=5000)


class RegenerateRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    message_id: str = Field(..., min_length=1, description="active leaf 中被重新生成 AI 的物理 ID")


class SwitchVersionRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    version_group_id: str = Field(..., min_length=1)
    branch_num: int = Field(..., ge=0)


