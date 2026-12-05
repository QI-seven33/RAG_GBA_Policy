"""附件生命周期。原文件在私有目录；PostgreSQL 保存元数据与会话归属。"""

import asyncio
import json
import secrets
import shutil
import sys
import subprocess
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile
from gba_policy.config import ATTACHMENT_DIR, ATTACHMENT_MAX_BYTES
from gba_policy.config import native_documents_enabled
from gba_policy.db.pg_store import get_pool

SUPPORTED = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf", ".docx", ".txt", ".md"}
# asyncio.Semaphore 内部维护一个计数器，初值就是你传的 2
PARSE_SLOTS = asyncio.Semaphore(2) # 同一时刻最多 2 个解析任务在跑

# 建表、建索引、跑一次回收
async def init_attachments(pool):
    async with pool.connection() as conn:
        # 在 PostgreSQL 里建 attachments 表（不存在才建）和 thread_id 索引（不存在才建），建完就完事——幂等，重复启动不报错
        # 幂等 = 同一个操作执行一次和执行 N 次，结果一样
        await conn.execute("""CREATE TABLE IF NOT EXISTS attachments (
            id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
            draft_id TEXT NOT NULL, thread_id TEXT REFERENCES threads(thread_id) ON DELETE CASCADE,
            access_key TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, kind TEXT NOT NULL,
            size BIGINT NOT NULL, page_count INTEGER NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            remote_id TEXT, remote_expires DOUBLE PRECISION
        )""")
        # 幂等增量升级：区分图片、文本与两种文档解析目的，避免配置切换后误用旧 file_id。
        # 原表、元数据、会话外键和历史附件都保留；旧图片的空 purpose 在适配层兼容。
        await conn.execute("ALTER TABLE attachments ADD COLUMN IF NOT EXISTS remote_purpose TEXT")
        await conn.execute("ALTER TABLE attachments ADD COLUMN IF NOT EXISTS remote_key_fingerprint TEXT")
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS attachments_thread_idx ON attachments(thread_id)"
        )
    await cleanup_drafts()

#把 attachment_id 转成磁盘目录的完整路径
def folder(attachment_id: str) -> Path:
    try:
        normalized = str(UUID(attachment_id))
    except (ValueError, TypeError):
        raise HTTPException(404, "附件不存在。")
    return ATTACHMENT_DIR / normalized

# 把数据库行 row（snake_case 字段）转成给前端看的公开 DTO（camelCase 字段），只挑 7 个允许暴露的字段
def public(row: dict) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "mime": row["mime"],
        "kind": row["kind"],
        "size": row["size"],
        "pageCount": row["page_count"],
        "accessKey": row["access_key"],
    }

# 按 id 查附件记录：先 UUID 校验防非法路径，再查库，查不到就 404，查到就把数据库行转成普通 dict 返回
async def find(attachment_id: str) -> dict:
    #调用 folder 函数校验路径是否合法
    folder(attachment_id)
    pool = await get_pool()
    async with pool.connection() as conn:
        row = await (
            await conn.execute(
                "SELECT * FROM attachments WHERE id=%s", (attachment_id,)
            )
        ).fetchone()
    if not row:
        raise HTTPException(404, "附件不存在或已经清理。")
    return dict(row)

# 鉴权：检查 access_key 是否匹配
async def authorize(attachment_id: str, key: str) -> dict:
    row = await find(attachment_id) # 先按 id 查库。查不到直接 404（附件不存在）
    # 避免时序攻击
    if not secrets.compare_digest(row["access_key"], key): # secrets.compare_digest 的保证是：不管两个字符串从哪一位开始不同，比较耗时都一样
        raise HTTPException(404, "附件不存在。")
    return row

# 解析器的调度层——它不解析，只负责"起子进程、等结果、读结果、报错" 成功时返回 parsed.json 解析出的 Python 对象（通常是 dict 或 list）；失败时抛 HTTPException（422），不会正常返回
async def parse_file(path: Path, suffix: str):
    # 解析器作为子进程运行：解析超时可以真正结束，不占住 FastAPI 的事件循环。
    async with PARSE_SLOTS:

        def run():
            try:
                subprocess.run(
                    [
                        sys.executable, # 当前 Python 解释器路径，保证子进程和主进程同一环境、同一套依赖。
                        str(Path(__file__).with_name("parser.py")), # tore.py 同目录下的 parser.py
                        str(path),
                        suffix,
                        # 子进程仍只做本地校验；允许把仅有图片的 DOCX 交给原生解析。
                        *(["--native-documents"] if native_documents_enabled() else []),
                    ],
                    timeout=45, # 子进程最多活 45 秒，超时SIGKILL 杀掉，抛 TimeoutExpired
                    check=False, # 子进程返回非 0 不抛异常（成功失败靠 parsed.json/error.txt 判断）
                    capture_output=True, # 吞掉子进程的 stdout/stderr，不污染主进程输出
                    creationflags=subprocess.CREATE_NO_WINDOW # Windows 下不弹黑框窗口；非 Windows 传 0
                    if sys.platform == "win32"
                    else 0, # Windows 用专属标志，其他平台用 0
                )
            except subprocess.TimeoutExpired:
                raise HTTPException(422, "解析超时，请压缩或拆分文件。")

        await asyncio.to_thread(run) # 丢线程池执行，不阻塞事件循环
    error = path.parent / "error.txt"
    # 判断：子进程有没有写错误文件
    if error.exists():
        # 不把解析器内部路径、堆栈返回浏览器。
        raise HTTPException(
            422, "文件无法解析：" + error.read_text(encoding="utf-8")[:180]
        )
    parsed = path.parent / "parsed.json"
    # 子进程有没有写成功结果
    if not parsed.exists():
        raise HTTPException(422, "无法解析文件，请确认文件格式。")
    return json.loads(parsed.read_text(encoding="utf-8"))

# 保存上传的文件：先校验文件类型，再解析，再写入数据库
async def save_upload(file: UploadFile, workspace_id: str, draft_id: str) -> dict:
    try:
        # 校验 draft_id 是合法 UUID
        # 前端传的草稿标识必须是 UUID 格式，否则 422。防止乱传的值进数据库
        UUID(draft_id)
    except ValueError:
        raise HTTPException(422, "草稿标识无效。")
    # 清洗文件名，取后缀
    # 只取路径最后一段，防目录穿越
    name = (file.filename or "attachment").replace("\\", "/").split("/")[-1]
    # 过滤不可打印字符，截断 180 字符
    # "".join(...) 就是"把可迭代对象里的字符串片段拼起来，分隔符为空"，结果是 str
    # 判断字符是否"可打印"，只保留可打印的字符
    name = "".join(c for c in name if c.isprintable())[:180] or "attachment"
    # 后缀白名单检查
    # 取文件名 name 的扩展名（后缀），并转成小写
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED:
        raise HTTPException(415, "支持图片、PDF、DOCX、TXT、MD；旧 DOC 请另存为 DOCX。")
    pool = await get_pool()
    # 查 workspaces 表里有没有这个 workspace_id → 没有就返回 404
    async with pool.connection() as conn:
        exists = await (
            await conn.execute(
                "SELECT 1 FROM workspaces WHERE workspace_id=%s", (workspace_id,)
            )
        ).fetchone()
    if not exists:
        raise HTTPException(404, "工作区不存在。")
    # 生成一个新的随机 UUID（版本 4），并把它转成标准字符串形式，赋给 attachment_id
    attachment_id = str(uuid4())
    # 调用 store.folder 获取附件文件路径：把 attachment_id 安全地转换成一个磁盘目录路径
    directory = folder(attachment_id)
    # 在 directory 这个路径上创建一个目录。等价于 Unix 的 mkdir 命令
    directory.mkdir(parents=True) # parents=True 如果父目录不存在，先递归创建所有缺失的父目录
    try:
        size = 0
        # .open("wb")：以二进制写模式打开。w 会截断已有文件（覆盖），b 表示二进制（不涉及编码，字节原样写入）
        # with ... as ...: 是 Python 的上下文管理器语法。作用是：进入块时打开文件，退出块时自动关闭文件——不管块里是正常结束还是抛异常。
        with (directory / "original").open("wb") as output:
            # read(n) 是 async 方法，所以 await
            # 每次读 1MB（1024 * 1024 字节）
            # 这是 Python 3.8+ 的海象运算符（walrus operator）:=，把"赋值"和"条件判断"合成一句
            while chunk := await file.read(1024 * 1024): # read() 到文件末尾返回 b""（空 bytes），是假值，循环终止。非空 bytes 是真值，继续循环
                # 累加本次读到的字节数
                size += len(chunk)
                # 超限检查
                if size > ATTACHMENT_MAX_BYTES:
                    raise HTTPException(
                        413,
                        f"单个附件不能超过 {ATTACHMENT_MAX_BYTES // 1024 // 1024} MB。",
                    )
                output.write(chunk)
        # 空文件检查
        if not size:
            raise HTTPException(422, "不能上传空文件。")
        # 调用 parse_file 解析文件内容
        parsed = await parse_file(directory / "original", suffix)
        row = {
            "id": attachment_id,
            "workspace_id": workspace_id,
            "draft_id": draft_id,
            "access_key": secrets.token_urlsafe(24),
            "name": name,
            "mime": parsed["mime"],
            "kind": parsed["kind"],
            "size": size,
            "page_count": len(parsed["pages"]),
        }
        async with pool.connection() as conn:
            await conn.execute(
                # 把上一轮组装的 row 字典，用参数化 SQL 插入 attachments 表
                """INSERT INTO attachments
                (id,workspace_id,draft_id,access_key,name,mime,kind,size,page_count)
                VALUES (%(id)s,%(workspace_id)s,%(draft_id)s,%(access_key)s,%(name)s,%(mime)s,%(kind)s,%(size)s,%(page_count)s)""",
                row,
            )
        return public(row)
    except BaseException:
        await asyncio.to_thread(shutil.rmtree, directory, True)
        raise
    finally:
        await file.close()

# 校验一批附件 ID——数量≤10 且不重复、每个附件必须属于当前工作区，并且要么属于当前会话，要么是当前草稿下的未绑定附件；全部通过就返回附件记录列表，否则抛 422/403。
async def validate_refs(
    ids: list[str], workspace_id: str, thread_id: str, draft_id: str | None
) -> list[dict]:
    # 最多 10 个附件，且不能重复
    # len(set(ids)) != len(ids)：有重复 ID 就拒绝（set 去重后长度变短说明重复）
    if len(ids) > 10 or len(set(ids)) != len(ids):
        raise HTTPException(422, "每条消息最多 10 个附件，且不能重复。")
    rows = []
    # 逐个查附件记录
    for attachment_id in ids:
        # 调用 find 查附件记录
        row = await find(attachment_id)
        # 附件必须属于当前会话；
        # 例外是"附件还没绑定会话（thread_id is None）且它属于当前草稿（draft_id == row["draft_id"]）"
        if row["workspace_id"] != workspace_id or (
            row["thread_id"] != thread_id
            and not (row["thread_id"] is None and draft_id == row["draft_id"])
        ):
            raise HTTPException(403, "附件不属于当前会话或草稿。")
        # 把当前循环里查到的这条附件记录 row，追加到列表 rows 末尾
        rows.append(row)
    return rows

# 把一批附件"绑定"到当前会话（thread）
async def bind_refs(ids, workspace_id, thread_id, draft_id):
    rows = await validate_refs(ids, workspace_id, thread_id, draft_id)  # # ① 只读校验
    pool = await get_pool() # # ② 拿连接池
    async with pool.connection() as conn, conn.transaction(): # # ③ 借连接 + 开事务
        for row in rows:  # # ④ 逐个绑定
            updated = await conn.execute(
                """UPDATE attachments SET thread_id=%s WHERE id=%s
                AND (thread_id=%s OR (thread_id IS NULL AND draft_id=%s))""",
                (thread_id, row["id"], thread_id, draft_id),
            )
            if updated.rowcount != 1: # # ⑤ 影响行数不是 1 → 冲突
                raise HTTPException(409, "附件已绑定其他会话，请重新上传。")
    # 调用public函数，把数据库内部记录 row（字典）转换成"可以安全返回给客户端"的公开版本
    return [public(row) for row in rows]

# 删一个“还没发送”的草稿附件
async def remove_draft(attachment_id, key):
    row = await authorize(attachment_id, key) # 鉴权
    if row["thread_id"]: # 检查是否已发送
        raise HTTPException(409, "已发送的附件随会话保留。")
    pool = await get_pool() # 获取数据库连接池
    async with pool.connection() as conn: #  借一个连接
        deleted = await (
            await conn.execute(
                "DELETE FROM attachments WHERE id=%s AND thread_id IS NULL RETURNING id",
                (attachment_id,),
            )
        ).fetchone() # 取下一行
    if deleted: # 检查是否删除成功
        await asyncio.to_thread(shutil.rmtree, folder(attachment_id), True)

# 它干两件事：① 删掉数据库里超过 24 小时还没发送的草稿附件；② 扫磁盘，删掉"有目录但数据库没记录"的孤儿目录（进程异常退出留下的）
async def cleanup_drafts():
    pool = await get_pool()
    async with pool.connection() as conn:
        rows = await (
            #  删掉数据库里超过 24 小时还没发送的草稿附件
            await conn.execute(
                "DELETE FROM attachments WHERE thread_id IS NULL AND created_at < NOW()-INTERVAL '24 hours' RETURNING id"
            )
        ).fetchall()
    for row in rows:
        await asyncio.to_thread(shutil.rmtree, folder(row["id"]), True)
    # 回收进程异常退出后尚未登记入库的文件夹，仅处理本模块生成的 UUID 目录。
    import time

    # 根目录都不存在，跳过
    if ATTACHMENT_DIR.exists():
        # 遍历根目录下每一项
        for directory in ATTACHMENT_DIR.iterdir():
            if (
                # is_dir() 判断它是不是目录，返回布尔值
                not directory.is_dir() # ① 不是目录（是文件），跳过
            # 判断这个路径是不是符号链接（软链接）。是的话为 True
                or directory.is_symlink()  # ② 是符号链接，跳过
                or directory.stat().st_mtime > time.time() - 86400 # ③ 24 小时内修改过，跳过
            ):
                continue
            try:
                # 把你传进去的东西（通常是字符串）解析成一个 128 位的 UUID 对象；格式不对就抛 ValueError
                UUID(directory.name)
            except ValueError:
                continue
            async with pool.connection() as conn:
                exists = await (
                    await conn.execute(
                        "SELECT 1 FROM attachments WHERE id=%s", (directory.name,)
                    )
                ).fetchone()
                # 数据库没记录 → 删目录
            if not exists:
                # shutil.rmtree 的第二个参数 True 是 ignore_errors=True——删失败（文件被占用、权限不足）不抛异常，静默跳过。因为数据库记录已经删了，磁盘删不掉只是残留，下一轮清理会处理
                await asyncio.to_thread(shutil.rmtree, folder(directory.name), True) # shutil 里的"递归删除整个目录树"函数

# 查某个会话（thread）下所有附件的 ID，返回一个字符串列表
async def thread_files(thread_id: str) -> list[str]:
    pool = await get_pool()
    async with pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT id FROM attachments WHERE thread_id=%s", (thread_id,)
            )
        ).fetchall()
    return [row["id"] for row in rows]

# 遍历一批附件 ID，逐个异步地递归删除它们对应的磁盘文件夹，删不掉也不报错
async def cleanup_folders(ids):
    for attachment_id in ids:
        await asyncio.to_thread(shutil.rmtree, folder(attachment_id), True)
