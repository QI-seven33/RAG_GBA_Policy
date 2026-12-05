from pydantic import BaseModel
from typing import Literal


# 复用你原有的 SearchSource 定义
class SearchSource(BaseModel):
    url: str
    title: str | None = None
    summary: str | None = None  # 新增：DeepSeek 搜索接口直接返回摘要，非常有用


class SearchArtifact(BaseModel):
    schema_version: Literal["1"] = "1"
    provider: str = "deepseek_tools"
    query: str
    execution_status: Literal["succeeded", "failed"]
    evidence_status: Literal["found", "empty", "unknown"]
    # 因为来源可能是网页，也可能是政策库，所以类型用 SearchSource 兼容
    # 注意：这里声明的是父类，PolicySource 的 chunk_id 等字段在 model_dump / checkpoint
    # 往返后会被裁掉（pydantic 按声明类型序列化）。需要可靠的 chunk_id 请读
    # HumanMessage.additional_kwargs["presentation"]，不要依赖重新装载后的 artifact.sources。
    sources: list[SearchSource] = []
    # 任务级说明：这一轮到底要回答什么、上一轮写到哪。只给兜底链路用，不算政策证据。
    task_note: str | None = None
    error_code: str | None = None
    latency_ms: int = 0

# 专用于 RAG 政策检索的模型，继承 SearchSource
class PolicySource(SearchSource):
    chunk_id: str  # Qdrant 中的 Point ID
    document_id: str | None = None  # 政策唯一标识
    policy_no: str | None = None  # 发文字号
    section_title: str | None = None  # 章节/条款标题
    city: str | None = None  # 所属城市
    status: str | None = None  # 现行/失效
    effective_from: str | None = None  # 生效日期
    effective_to: str | None = None  # 有效期
    verified_at: str | None = None  # 人工核验日期
    scope_note: str | None = None  # 适用范围提醒（谁可申领、能否叠加等）
    document_type: str | None = None  # 资料类型（政策原文/办理指南/常见问题）
    source_url: str | None = None
