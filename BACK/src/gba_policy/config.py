import os
from pathlib import Path
from dotenv import load_dotenv

# 固定到 BACK/.env，PyCharm 从不同工作目录运行也能读取同一份配置。
BACK_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACK_DIR / ".env", override=False)

DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DB_URI = os.getenv("DB_URI", "")
QDRANT_URL = os.getenv("QDRANT_URL", "http://127.0.0.1:6335")
COLLECTION_NAME = os.getenv("COLLECTION_NAME", "gba_policies")
EMBEDDING_BASE_URL = os.getenv("EMBEDDING_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
EMBEDDING_API_KEY = os.getenv("EMBEDDING_API_KEY", "")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "qwen3.7-text-embedding-flash")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1024"))
ENABLE_WEB_SEARCH = os.getenv("ENABLE_WEB_SEARCH", "false").lower() == "true"
COMPACT_TRIGGER_TOKENS = int(os.getenv("COMPACT_TRIGGER_TOKENS", "600000"))
CORS_ORIGINS = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if item.strip()]

# 本地附件存储与限制；目录不通过 StaticFiles 暴露。
ATTACHMENT_DIR = Path(os.getenv("ATTACHMENT_DIR", str(BACK_DIR / "storage" / "attachments"))).resolve()
ATTACHMENT_MAX_BYTES = int(os.getenv("ATTACHMENT_MAX_MB", "20")) * 1024 * 1024

# 2026-11-13：DeepSeek 原生文档输入；关闭后仍可使用旧的本地分页读取工具。
DEEPSEEK_NATIVE_DOCUMENTS = os.getenv("DEEPSEEK_NATIVE_DOCUMENTS", "true").lower() == "true"
DEEPSEEK_DOCUMENT_PURPOSE = os.getenv("DEEPSEEK_DOCUMENT_PURPOSE", "rich_layout_recognition")
if DEEPSEEK_DOCUMENT_PURPOSE not in {"text_recognition", "rich_layout_recognition"}:
    raise ValueError("DEEPSEEK_DOCUMENT_PURPOSE 只能是 text_recognition 或 rich_layout_recognition")


def native_documents_enabled():
    # 官方文档输入目前只支持 Flash；Pro 等模型继续走本地工具，避免发送不支持的块。
    return DEEPSEEK_NATIVE_DOCUMENTS and DEEPSEEK_MODEL in {
        "deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"
    }
