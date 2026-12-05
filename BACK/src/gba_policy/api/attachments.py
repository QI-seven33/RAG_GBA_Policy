"""浏览器只访问本项目附件 API；不接触 DeepSeek Key、远端 file_id 或磁盘路径。"""

from fastapi import APIRouter, File, Form, Query, UploadFile, HTTPException
from fastapi.responses import FileResponse
from api_exception import ResponseModel
from gba_policy.accounts.dependencies import User
from gba_policy.attachments import store

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


@router.post("")
async def upload_attachment(
    user: User,
    file: UploadFile = File(...),
    draft_id: str = Form(...),
):
    return ResponseModel(
        data=await store.save_upload(file, user["workspace_id"], draft_id), message="附件已就绪"
    )

# 浏览器通过它拿到附件的实际内容——图片预览、PDF 预览、文件下载，全靠这一个接口
@router.get("/{attachment_id}/content")
async def attachment_content(
    attachment_id: str,
    user: User,
    key: str = Query(...),
    thumbnail: bool = False,
    download: bool = False,
):
    # 调用 store.authorize 验证附件是否存在：验证"这个 access_key 是不是这个附件的合法凭证"，是就返回附件记录，不是就 404
    row = await store.authorize(attachment_id, key)
    if row["workspace_id"] != user["workspace_id"]:
        raise HTTPException(404, "附件文件不存在。")
    # 调用 store.folder 获取附件文件路径：把 attachment_id 安全地转换成一个磁盘目录路径
    path = store.folder(attachment_id) / (
        "thumbnail.jpg" if thumbnail and row["kind"] == "image" else "original"
    )
    if not path.exists():
        raise HTTPException(404, "附件文件不存在。")
    return FileResponse(
        path,
        media_type="image/jpeg"
        if thumbnail and row["kind"] == "image"
        else row["mime"],
        filename=row["name"],
        content_disposition_type="attachment" if download else "inline",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )

# 只给"文本类附件"（TXT/MD）用，返回解析后的纯文本内容，供前端在线编辑
@router.get("/{attachment_id}/text")
async def attachment_text(attachment_id: str, user: User, key: str = Query(...)):
    row = await store.authorize(attachment_id, key) # 鉴权验证附件是否存在
    if row["workspace_id"] != user["workspace_id"]:
        raise HTTPException(404, "附件文件不存在。")
    # 类型闸门：只允许文本附件被编辑
    if row["mime"] not in {"text/plain", "text/markdown"}:
        raise HTTPException(415, "仅文本附件可在此编辑。")
    import json

    parsed = json.loads(
        (store.folder(attachment_id) / "parsed.json").read_text(encoding="utf-8")
    )
    return ResponseModel(data={"text": parsed["pages"][0]["text"]})

# 草稿附件可删，已发送附件不可删
@router.delete("/{attachment_id}")
async def delete_draft_attachment(attachment_id: str, user: User, key: str = Query(...)):
    # 鉴权验证附件是否存在
    row = await store.authorize(attachment_id, key)
    if row["workspace_id"] != user["workspace_id"]:
        raise HTTPException(404, "附件文件不存在。")
    await store.remove_draft(attachment_id, key) # 删除草稿附件
    return ResponseModel(data={}, message="已移除草稿附件")
