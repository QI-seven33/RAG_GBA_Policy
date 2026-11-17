# DeepSeek 原生附件改造：2026-11-13

## 这次接入的是什么

DeepSeek 今天新增 File Parsing：先向 `/files` 上传并解析文件，成功后返回 `file_id`，然后在 Chat Completions 的用户消息中引用它。它是模型输入能力，不需要注册一个虚构的“DeepSeek读文件工具”。现有 `read_attachment` 才是项目自己的 LangGraph 工具。

- [发布说明](https://api-docs.deepseek.com/updates/)
- [文档解析指南](https://api-docs.deepseek.com/guides/document_parsing/)
- [上传协议与purpose](https://api-docs.deepseek.com/guides/files_api/)
- [Chat Completions文件块](https://api-docs.deepseek.com/api/create-chat-completion/)

新增解析路径适用于 `deepseek-flash`，并兼容官方仍路由到Flash的两个旧别名。没有迁移聊天框架，没有接入本次发布的联网搜索、URL阅读或语音等无关功能。

## 沿一次发送逐步看代码

### 1. 本地接收仍保留

阅读 `src/gba_policy/attachments/store.py` 的 `parse_file`，再读 `parser.py` 的 DOCX 分支。

上传仍经过类型、大小、结构校验；原文件仍在私有目录，数据库仍保存元数据与会话归属，浏览器仍只得到附件卡片所需的描述。

新增 `--native-documents` 参数让解析子进程允许“只有图片、没有可提取文字”的DOCX。旧逻辑会拒绝这类文件；现在可由原生版面解析读取。只有图片的DOCX会标记 `requires_native`，兼容工具遇到它会说明无法直接提取，避免把空文字当成成功读取。关闭原生模式时保留原来的拒绝行为。

原来的20MB、PDF最多100页、文字最多200万字符等项目限制没有扩大。前端接受格式没有扩张，仍是图片、PDF、DOCX、TXT、MD。

### 2. 新旧数据库兼容

`init_attachments` 新增一次幂等操作：

```sql
ALTER TABLE attachments ADD COLUMN IF NOT EXISTS remote_purpose TEXT
```

`remote_id` 和 `remote_expires` 原本就有；新增字段区分文件是按哪种purpose上传的。切换解析模式后不能继续误用旧模式的file_id。旧图片记录的空purpose继续按 `user_data` 兼容。

无需手动删除表或附件。正常重启后端时由原有启动流程补齐字段，本次没有在用户业务表上提前执行迁移。

### 3. 模型调用前临时组装

阅读 `src/gba_policy/attachments/context.py` 的 `model_messages`：

```text
checkpoint中的HumanMessage：用户原文 + 本地附件引用
    ↓ model_copy(deep=True)
仅用于模型调用的副本：原文 + 附件清单 + 原生file块
    ↓ DeepSeekChatOpenAI
Chat Completions：{"type":"file","file_id":"file-api-..."}
```

图片的原有路径继续使用；文档根据类型选择purpose：

| 文件 | purpose | 阅读内容 |
|---|---|---|
| 图片 | user_data | 模型直接看图 |
| TXT / MD | user_data | 文件文字；上传前用本地解析结果统一为UTF-8 |
| PDF / DOCX | rich_layout_recognition（默认） | 文本及解析器从文中裁出的图片 |
| PDF / DOCX | text_recognition（可配置） | 文本，不保留文中图片 |

没有把全文、云端file_id塞回用户消息；前端卡片、复制消息、历史列表、重放版本仍使用本地附件引用。原有适配器已经支持DeepSeek的平铺file块，本次不必再重写它。

### 4. 上传、缓存与中止

阅读 `remote_file_id`：

- 把旧的图片上传逻辑泛化为图片和文档共用；`image_file_id` 作为原有入口保留。
- `purpose` 必须在multipart文件字段之前；httpx先序列化data，再序列化files，测试会核对这个顺序。
- 同一附件仍使用PostgreSQL事务级建议锁，防止并发首次上传同一文件多次。
- 缓存同时核对purpose和到期时间；原有24小时云端有效期继续保留。过期后按本地原文件重新上传。
- 原50秒超时不能覆盖文档上传与解析，现为260秒；文件解析期间服务端可能不返回任何字节。
- `CancelledError` 不会被当作普通解析失败吞掉，因此用户点击中止可以结束本地等待。官方服务若已收到文件，可能仍会完成解析并计费；TTL限制这类云端文件的保留时间。
- 上传给DeepSeek的中文文件名按UTF-8字节长度限制到512字节以内，本地展示名不变。

### 5. 保留兼容路径，不谎称已经读过

原 `read_document`、`read_attachment`、PDF本地渲染和扫描页视觉转写继续保留。它们的学习注释没有删除。

以下情况用原有分页读取入口：关闭原生模式、所选模型不支持、代理或解析服务不可用、历史文档太多、文件过长。

官方每次最多20个文档引用，重复引用也计数；项目优先给最近20份文档原生输入。由于文件全文在服务端注入，不会被现有本地token统计完整计入，项目额外给原生全文设置512KiB保守预算，扫描页按32KiB/页估算；超出预算只保留清单，模型需按需调用原有工具。服务端解析出的真实文字、图片数和总上下文仍可能触发官方限制，估算不等于精确计数。

失败、容量回退的文档会明确标记“本次未提供原生文件块”。成功的文件才告诉模型可直接阅读。原生输入不产生一个 `read_attachment` 工具调用，所以runtime里不会凭空新增工具执行记录。

### 6. 系统提示和学习注释

`src/gba_policy/chat/llm.py` 把“所有文档都必须调用工具”改为：原生文件直接读，没有文件块再用工具。原三条附件提示保留为注释，并写明变更原因。

`attachments-walkthrough.md` 原学习流程保留，只在开头补充版本说明。其他修改文件中的原有Python注释逐条检查保留。

## 配置和启用

`.env.example` 新增：

```dotenv
DEEPSEEK_NATIVE_DOCUMENTS=true
DEEPSEEK_DOCUMENT_PURPOSE=rich_layout_recognition
```

两项都有默认值；现有配置为 `deepseek-flash` 时，重启后端即可使用，无需改真实 `.env`。需要旧方式时设 `DEEPSEEK_NATIVE_DOCUMENTS=false` 并重启。需要纯文本解析时将purpose设为 `text_recognition`。

文档解析成功时按页收费；后续引用文件还会产生输入token费用。TXT/MD以user_data上传不收文档解析费，但阅读产生的输入token仍计费。24小时后重新上传PDF/DOCX会再次解析，不是永久免费缓存。具体价格以[官方定价](https://api-docs.deepseek.com/quick_start/pricing/)为准。

## 验证记录

- Docker启动后补跑数据库测试，附件回归、原生文档测试及消息展示回归共23项全部通过。
- 新增离线测试覆盖multipart顺序、purpose缓存切换与过期、并发重复上传、UTF-8文本、历史不被改写、20份计数、长文预算、失败回退、中止传播、图片型DOCX。
- 真实API验证使用临时生成的微型DOCX（含文字和图片），完成官方解析、file_id引用、LangChain流式读取，正确返回文档内随机校验码；云端测试文件随后删除。没有上传用户的政策文件或历史附件。
- 数据库回归使用随机独立schema及HTTP模拟，验证附件绑定、权限、历史、版本重放和缓存，并在结束后清理测试schema。未改动用户会话；未为测试启动项目服务，未执行政策切分或入库。
