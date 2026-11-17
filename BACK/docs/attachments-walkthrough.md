# 附件功能：按一次发送的顺序学习

> 版本说明（2026-11-13）：下文保留首次实现的流程与学习内容。新版本优先使用 DeepSeek 原生文档输入；这里的 `read_attachment` 与扫描页视觉转写仍作为兼容路径。新旧对照、配置和验证见同目录 `deepseek-native-documents-2026-11-13.md`。

本次实现沿用 React + FastAPI + LangGraph + PostgreSQL，没有引入新的聊天框架、对象存储服务或向量库。

## 先看完整流程

```text
选择文件 / 粘贴 / 拖拽
  → ChatThread 收集 File
  → useAttachmentDraft 管理 uploading / ready / error
  → POST /api/attachments 上传原文件
  → 私有目录保存 + 独立进程解析 + PG 保存元数据
  → 输入框显示小附件卡片
  → 用户点击发送：query + attachment_ids + draft_id
  → chat_stream 把附件绑定到主会话
  → HumanMessage 只保留用户原文 + attachments 引用
  → 模型调用中间件临时组装附件清单、图片 file_id
  → 文档由 read_attachment 工具读取
  → SSE 输出正文与 runtime
  → 历史接口返回 text 与 attachments 两个独立字段
  → MessageItem 继续显示附件卡片
```

## 第 1 步：输入框怎样接到文件

阅读 `FRONT/src/components/ChatThread.tsx` 的表单、隐藏 file input、`onPaste` 和 `onDrop`。

- 点击加号触发浏览器文件选择器，支持多选；选择完成后清空 input 的 value，允许再次选择同名文件。
- 剪贴板有 File 时优先上传文件，防止同时把剪贴板中的其他文本重复粘进去。
- 剪贴板的纯文本超过 `LONG_TEXT` 时生成 TXT 文件；已有短问题保留。
- 普通输入由 `ChatPage` 的 `onDraftChange` 处理，整段输入超过阈值时也生成 TXT 文件。
- `LONG_TEXT = 4000` 集中定义在 `FRONT/src/lib/attachments.ts`，修改这里即可调整阈值。
- 附件未就绪或失败时，发送按钮不可用；可移除失败卡片后重新添加。

浏览器不一定能把资源管理器复制的文件暴露给网页。截图和图片粘贴可用，文档粘贴以浏览器实际提供 File 为准；文件选择、拖拽始终保留。

## 第 2 步：草稿附件状态为什么单独放一个 Hook

阅读 `FRONT/src/lib/useAttachmentDraft.ts`。

- `items` 给 React 渲染卡片。
- `current` 是同步引用，用于处理多个文件同时上传、快速移除时的竞争。
- 每个上传有自己的 `AbortController`。
- `preview` 是临时 Blob URL，供本地图片立即预览；移除、发送、卸载时回收。
- 上传完成后才有服务端返回的 `attachment` 引用。
- 用户切换会话或新建对话，丢弃的是草稿，不会删除已经发送的附件。
- `clear(false)` 用于发送：清空输入框卡片，但保留服务端文件，随后绑定到消息。

文本附件预览和编辑在 `AttachmentCards.tsx`。修改后生成新 File，重新上传；已发送的附件只读，避免历史版本被原地修改。

## 第 3 步：上传请求和后端入口

阅读 `FRONT/src/lib/attachments.ts` 和 `BACK/src/gba_policy/api/attachments.py`。

上传使用浏览器原生 `FormData`，字段是：

```text
file          二进制文件
workspace_id  当前工作区
draft_id      当前草稿的随机标识
```

不要手动给 FormData 设置 Content-Type；浏览器会补 multipart boundary。

接口职责：

| 接口 | 作用 |
| --- | --- |
| POST /api/attachments | 保存、解析文件，返回附件描述 |
| GET /api/attachments/{id}/content | 原文件、图片缩略图、下载 |
| GET /api/attachments/{id}/text | 文本附件预览/编辑时读取文字 |
| DELETE /api/attachments/{id} | 移除尚未发送的草稿附件 |

浏览器拿不到磁盘路径、DeepSeek Key 和云端 file_id。预览使用本项目后端 URL。

## 第 4 步：文件落在哪里，数据库存什么

阅读 `BACK/src/gba_policy/attachments/store.py`。

默认结构：

```text
BACK/storage/attachments/<UUID>/
  original          原文件；文件名不参与磁盘路径拼接
  parsed.json       本地解析得到的文字、页码与扫描页标记
  thumbnail.jpg     图片缩略图
  ocr-<页码>.txt    扫描页识别缓存（实际读取时生成）
```

PG 的 `attachments` 表保存 ID、工作区、草稿标识、所属主会话、原始文件名、真实类型、大小、页数、访问 key，以及 DeepSeek 文件 ID 和过期时间。

文件访问 key 是随机的不透明凭证，不能替代未来的多用户登录鉴权；本次保持项目现有单用户/工作区结构，发送时额外检查会话与草稿归属，工具只读取当前对话持有的附件。

目录不通过 StaticFiles 暴露，已经加入 `.gitignore`。后端启动时建表，之后每小时回收超过 24 小时的未发送草稿，也清理异常退出留下的过期孤立目录。

删除主会话时，PG 外键清除附件元数据，然后清理本地文件。版本分支共享原附件，不因某一次重新生成而复制或删除文件。

## 第 5 步：为什么解析器独立成文件

阅读 `BACK/src/gba_policy/attachments/parser.py` 以及 `store.parse_file`。

- TXT / MD：识别 UTF-8、带 BOM 的 UTF-16、GB18030。
- DOCX：用 python-docx，按正文顺序读段落、表格。
- PDF：用 pypdf 提取文字、保留页码。几乎没有文字的页标记为扫描页，上传时不立即花费模型调用。
- 图片：Pillow 验证实际图片内容、生成缩略图；扩展名不是最终格式依据。

解析在独立子进程执行，45 秒超时可以真正结束进程。单文件默认 20 MB，PDF 最多 100 页，文档文字最多 200 万字符；超限返回明确错误，不直接静默截断。

DOCX 的嵌入图片不在段落/表格提取范围内，可把它单独上传或转成 PDF。旧 DOC 格式需转换为 DOCX。

## 第 6 步：发送为什么改成 ID，而不是 attachment_text

阅读 `schemas/chat.py`、`api/chat.py`、`chat/service.py` 和前端 `ChatPage.runTurn`。

新的请求形式：

```json
{
  "thread_id": "当前主会话",
  "query": "请整理申请材料",
  "attachment_ids": ["附件的 UUID"],
  "draft_id": "上传时的草稿标识"
}
```

接口在 SSE 开始前检查附件归属，让非法附件请求返回真实 HTTP 错误码。会话建立后，服务层将草稿附件绑定到主会话。

原先的 `attachment_text[:30000] + user_query` 已删除。现在 `HumanMessage.content` 只保存用户问题，`additional_kwargs['attachments']` 保存展示所需引用。

只有附件、没有文字也允许发送；会话标题使用文件名。左侧标题不混入解析全文。

## 第 7 步：图片 API 为什么不做成工具

阅读 `attachments/context.py` 的 `image_file_id`、`model_messages`、`attachments_for_model`。

Files API 是程序上传图片的接口。图片理解是模型接收多模态内容块的能力，都不需要让模型自己决定“是否调用上传工具”。

发送后，第一次需要图片时：后端调用 DeepSeek Files API，得到 file_id，PG 缓存。远端文件设置 24 小时有效期，过期后利用本地原图重新上传。

中间件复制消息，仅在本次模型调用中加入附件清单和图片内容块，不回写原 HumanMessage。由此把“用户看到的消息”和“给模型的输入”分开。

`attachments/deepseek_adapter.py` 是一个重要兼容点：当前 LangChain 会把 file_id 转成 OpenAI 的嵌套 file 结构，DeepSeek 要求外层 file_id。因此在最终请求序列化处做很小的格式适配。测试通过实际 ChatOpenAI 调用和 HTTP MockTransport 验证出站 JSON，不只检查内存对象。

`chat/llm.py` 使用这个适配器，同时按官方格式设置 `thinking: {type: disabled}`。项目的 API Key 和实际模型配置没有改写。

当前官方推荐模型名为 deepseek-flash。项目原来的 deepseek-v4-flash 是仍可调用的兼容别名。图片能力需要 Flash 系列，不能假设任何文本模型都有图片能力。

## 第 8 步：文档为什么做成 read_attachment 工具

阅读 `attachments/context.py` 的 `read_document` 和 `read_attachment`，再看 `chat/graph.py` 的工具列表。

模型先看到附件清单（ID、文件名、页数、类型），再按问题调用读取工具：

```text
attachment_id  只能来自当前对话已发送的附件
start_page     从哪一页/段开始
query          可选关键词；用于已有可提取文字的页面
offset         当前读取结果的字符偏移，长页面可继续读取
```

一次最多两个页/段、16000 字符。返回中明确说明后续页码或 offset，不把未读取的内容当成已经读完。

扫描页使用 pypdfium2 渲染，再调用 DeepSeek 图片理解转写文字。PDFium 不支持并发线程调用，因此渲染加互斥锁；识别结果按页缓存，重复提问不重复 OCR。未识别的扫描页不能声称已经完成关键词搜索。

`ToolRuntime` 由 LangGraph 注入，不是让模型填写的 JSON 参数。工具从 state 中取得允许读取的附件 ID，模型不能凭空读另一会话的附件。

工具返回 `(content, artifact)`：

- content 给模型，标准 ToolMessage 仍会保留本次有限的读取片段，供后续推理使用。
- artifact 给程序，记录耗时、状态和供 runtime 展开的简短预览。
- 原始附件全文和二进制文件仍独立存储，历史接口不把这些 ToolMessage 展成用户消息。

`evaluate_node` 的政策证据门禁忽略附件工具，不把用户材料当作已经找到权威政策；原政策库仍走 search_policy。附件不会自动导入 Qdrant。

## 第 9 步：历史、版本与 runtime

- `service._flatten_messages` 返回用户的 `text` 和 `attachments` 两个字段。
- `lib/chat.ts`、`lib/messages.ts` 增加附件描述类型和映射。
- `MessageItem.tsx` 在文字气泡旁显示 `AttachmentCards`，不展开解析全文。
- 编辑重发、重新生成的分支接口返回附件引用，前端重放时携带同一组 ID。
- 重新生成会更换物理 messageId，前端 adopt 使用稳定版本组与版本号补同步，避免编辑继续使用旧 ID。
- `chat/presentation.py` 保存工具读取预览，`MessageRuntime.tsx` 显示“读取附件”，保持默认折叠、无阴影。
- `attachments.css` 只负责附件卡片和预览窗；卡片高度 64px，PDF 红、Word 蓝、文本金色，图片为小缩略图。

## 第 10 步：配置、运行与验证

依赖已经加入 pyproject.toml 并更新 uv.lock：python-multipart、pypdf、python-docx、pypdfium2、Pillow。没有增加前端运行时依赖。

新配置位于 config.py 与 BACK/.env.example：

```text
ATTACHMENT_DIR     可选，默认 BACK/storage/attachments
ATTACHMENT_MAX_MB  默认 20
```

重启现有后端后会自动创建新表，不需要手动执行 SQL。前端开发服务器通常会自动热更新。

`BACK/tests/test_attachments.py` 包括文本完整性、DOCX 表格顺序、PDF 扫描页与页数限制、图片真实类型、上传/历史/归属、版本继承、删除清理、OCR 缓存，以及最终 DeepSeek 请求格式。

数据库测试需显式设置 `GBA_ATTACHMENT_TEST_DB=1`。它创建随机独立 schema，结束后移除，只用模拟 DeepSeek HTTP 响应，不读取用户会话、不产生模型费用。保留原 `test_chat_presentation.py` 的 7 项中止与展示回归，总计 15 项通过。

本次另外完成前端类型检查、生产构建和浏览器实测：本地多文件上传、图片粘贴、长文本转附件、文本附件编辑、图片预览、发送及刷新后保留 5 张附件卡片。真实 DeepSeek 账户调用效果还需要在重启后端后用实际问答确认；测试没有伪称付费 API 已实测。

## 官方参考

- DeepSeek Files API：https://api-docs.deepseek.com/zh-cn/guides/files_api/
- DeepSeek 图像理解：https://api-docs.deepseek.com/zh-cn/guides/vision/
- 模型和兼容别名：https://api-docs.deepseek.com/zh-cn/quick_start/pricing/
- pypdf 提取文字：https://pypdf.readthedocs.io/en/stable/user/extract-text.html
- python-docx：https://python-docx.readthedocs.io/en/latest/
- PDFium 线程限制：https://pypdfium2.readthedocs.io/en/stable/python_api.html#incompatibility-with-threading
