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
    sources: list[SearchSource] = []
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
    effective_to: str | None = None  # 有效期
    source_url: str | None = None
