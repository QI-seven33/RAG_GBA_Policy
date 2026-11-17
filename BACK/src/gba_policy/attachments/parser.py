"""只负责本地解析：在独立进程中运行，不接触数据库或模型 API。"""

import json
import sys
import zipfile
from pathlib import Path

# PDF 最多 100 页，文字最多 200 万字符
MAX_PAGES = 100
MAX_TEXT = 2_000_000

# 输入一个文件路径和后缀，按后缀分四支解析，返回一个描述解析结果的 dict（kind / mime / pages）
def parse(path: Path, suffix: str, *, native_documents: bool = False) -> dict:
    pages = []

    # TXT / MD 分支
    if suffix in {".txt", ".md"}:
        # 把 path 指向的文件的全部内容一次性读成 bytes（字节串），赋给 data
        # 读成原始字节
        data = path.read_bytes()
        for encoding in (
            ("utf-16", "utf-8-sig", "gb18030")
            if data.startswith((b"\xff\xfe", b"\xfe\xff"))
            else ("utf-8-sig", "gb18030")
        ):
            try:
                # decode() 是 Python 内置方法，把字节按指定编码转成字符串。依次试 utf-16 / utf-8-sig / gb18030，这就是全部"技术
                text = data.decode(encoding)
                break
            except UnicodeError:
                continue
        else:
            raise ValueError("无法识别文本编码，请另存为 UTF-8。")
        if "\x00" in text:
            raise ValueError("文件不是有效的文本。")
        pages = [{"page": 1, "text": text}]

    # DOCX 分支
    elif suffix == ".docx":
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        # 把 path 当作 ZIP 压缩包打开，得到一个 ZipFile 对象
        with zipfile.ZipFile(path) as archive:
            # 把 ZIP 包内所有文件解压后的大小加起来，如果超过 50MB 就拒绝
            # info 是 zipfile.ZipInfo 对象，代表 ZIP 包里的一个成员（一个文件或目录）的元数据。infolist() 返回的是 list[ZipInfo]
            if sum(info.file_size for info in archive.infolist()) > 50 * 1024 * 1024: # archive.infolist()：返回包内所有成员（文件/目录）的元数据列表
                raise ValueError("文档解压后过大，请拆分后上传。")
            # 检查 ZIP 包（.docx）里有没有 word/document.xml 这个文件；没有就说明它不是合法的 Word 文档，拒绝解析
            if "word/document.xml" not in archive.namelist():
                raise ValueError("文件不是有效的 DOCX。")
            # 检查 .docx 包内有没有图片文件
            # 只要存在任意一个路径以 word/media/ 开头的成员，就认为文档里含图片，has_images 为 True
            # archive.namelist() 返回包内所有成员路径的字符串列表
            # name.startswith("word/media/") 对每个路径判断是否以 word/media/ 开头
            # any(...) 生成器表达式惰性求值，一旦遇到第一个 True 就立即返回 True，不再检查后面的（短路）
            has_images = any(name.startswith("word/media/") for name in archive.namelist())
        #  解析整个 DOCX
        document = Document(path)
        lines = []
        # 按文档顺序遍历段落和表格
        # iter_inner_content() 是这个Document对象的方法，用来按文档真实顺序遍历段落和表格
        for block in document.iter_inner_content():
            # isinstance(obj, 类型) 判断 obj 是不是指定类型（或其子类）的实例，返回 True/False
            if isinstance(block, Paragraph):
                lines.append(block.text)
            elif isinstance(block, Table):
                lines.extend(
                    " | ".join(cell.text for cell in row.cells) for row in block.rows
                )
        pages = [{"page": 1, "text": "\n".join(lines)}]
        if not pages[0]["text"].strip():
            # 旧行为保留在兼容分支；原生解析现在能读取文中的图片，无须拒绝这类 DOCX。
            if not (native_documents and has_images):
                raise ValueError("DOCX 中没有可提取的文字，请将图片内容导出为 PDF 或图片。")
            pages[0]["requires_native"] = True
    # PDF 分支
    elif suffix == ".pdf":
        from pypdf import PdfReader
        # 把整个文件读成 bytes
        # bytes 的 lstrip()，去掉开头的空白字节（空格、\t、\n、\r 等）
        # 判断是否以 b"%PDF-" 开头
        if not path.read_bytes()[:1024].lstrip().startswith(b"%PDF-"):
            raise ValueError("文件不是有效的 PDF。")
        # 用 pypdf 打开 PDF 文件，得到一个可读取页面的 PdfReader 对象
        reader = PdfReader(path)
        # 如果 PDF 加密了，就尝试用空密码解密
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("请先解除 PDF 密码保护。")
        # 页数超过上限（MAX_PAGES）就拒绝，要求拆分
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"PDF 最多 {MAX_PAGES} 页，请拆分后上传。")
        # 逐页遍历，index 从 0 开始，page 是当前页对象
        for index, page in enumerate(reader.pages):
            contents = page.get_contents()
            # 取这一页的内容流（绘制指令数据），可能是 None（空页）
            # 如果内容流解压后超过 8MB，说明这页太复杂（矢量图/大量指令），拒绝，防解析卡死
            if contents is not None and len(contents.get_data()) > 8 * 1024 * 1024:
                raise ValueError(f"第 {index + 1} 页过于复杂，请压缩或拆分 PDF。")
            # 提取这一页的文本；提取失败返回 None 时兜底成空字符串 ""
            text = page.extract_text() or ""
            pages.append(
                {"page": index + 1, "text": text, "scan": len(text.strip()) < 10}
            )
            if sum(len(item["text"]) for item in pages) > MAX_TEXT:
                raise ValueError("PDF 文字超过 200 万字符，请拆分后上传。")
    # 图片分支
    else:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = 32_000_000 #  ① 防解压炸弹：超过 3200 万像素直接抛错
        with Image.open(path) as image:  # ② 打开图片（自动识别格式）
            if image.format not in {"JPEG", "PNG", "GIF", "WEBP"}:
                raise ValueError("仅支持 JPEG、PNG、GIF、WebP 图片。") # ③ 只放行这四种格式
            image.seek(0)  # ④ GIF 等多帧图回到第一帧  把图片的“当前帧”定位到第 0 帧（第一帧）
            image.load()   # ⑤ 强制解码，触发像素上限检查
            image.thumbnail((240, 240))  # ⑥ 等比缩到最长边 240px，原地修改
            # ⑦ 转 RGB（去 alpha）存 JPEG 缩略图
            image.convert("RGB").save(path.parent / "thumbnail.jpg", quality=85)
            return {"kind": "image", "mime": Image.MIME[image.format], "pages": []}
    if not pages or sum(len(page["text"]) for page in pages) > MAX_TEXT:
        raise ValueError("文档为空或文字超过 200 万字符，请拆分后上传。")  # ⑨ 空文档 / 超字数拒绝
    return {
        "kind": "document",
        "mime": {
            ".pdf": "application/pdf",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".txt": "text/plain",
            ".md": "text/markdown",
        }[suffix],
        "pages": pages,
    }


if __name__ == "__main__":
    # 从命令行参数里取第 1 个参数（要解析的文件路径），把它包装成 Path 对象，赋给 source
    source = Path(sys.argv[1])
    try:
        # 调用 parse() 解析文件——传文件路径、后缀，再检查命令行里有没有 --native-documents 开关来决定是否启用某模式，把返回值（解析结果字典）赋给 result
        result = parse(source, sys.argv[2], native_documents="--native-documents" in sys.argv[3:])
        (source.parent / "parsed.json").write_text(
            # 把 Python 对象 result（这里是解析结果字典）序列化成 JSON 格式的字符串；ensure_ascii=False 让中文原样输出，不转成 \uXXXX 转义。
            json.dumps(result, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as error:
        (source.parent / "error.txt").write_text(
            str(error)
            if isinstance(error, ValueError)
            else "文件损坏或内容无法识别，请转换格式后重试。",
            encoding="utf-8",
        )
        sys.exit(1)
