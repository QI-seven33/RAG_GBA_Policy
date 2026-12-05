# Explore 账号系统与个人设置学习资料

在 Explore 中，登录把浏览器当前的操作关联到一个账号。后端据此决定可以读取哪些会话和附件，以及这轮问答使用哪一把 DeepSeek API Key。设置页和管理员后台分别提供维护账号资料的入口。学习时可以先跟一次普通登录，再跟一次问答，观察账号身份怎样从 Cookie 传到数据库查询和模型调用。

## 从页面找到后端入口

| 页面 | 当前入口 | 必读代码 |
| --- | --- | --- |
| 问答与账号菜单 | `#/chat` 左下角。访客可以编辑草稿，发送或上传附件会引导登录 | [AccountMenu.tsx](../../../FRONT/src/components/AccountMenu.tsx) · [ChatPage.tsx](../../../FRONT/src/pages/ChatPage.tsx) |
| 登录和注册 | `#/login`，注册模式为 `#/login?mode=register` | [LoginPage.tsx](../../../FRONT/src/pages/LoginPage.tsx) |
| 设置 | `#/settings`。个人资料、密钥和偏好分别展示，缺 Key 时直接跳到 `#/settings?section=deepseek` | [SettingsPage.tsx](../../../FRONT/src/pages/SettingsPage.tsx) · [accounts.css](../../../FRONT/src/styles/accounts.css) |
| 管理员 | `/admin`。这是浏览器路径，普通页面用 `#` 后面的地址切换 | [App.tsx](../../../FRONT/src/App.tsx) · [AdminPage.tsx](../../../FRONT/src/pages/AdminPage.tsx) |

`App.tsx` 用 `GET /api/accounts/me` 恢复普通用户的登录状态。问答页已经打开时，往返登录或设置页面会保留草稿。`ChatPage` 用账号 ID 作为 React `key`，切换账号时会重新挂载。`accountRequest()` 负责解析账号接口的 JSON 和错误码，底层 `apiFetch()` 使用 `credentials: 'include'` 随请求发送 Cookie。本地 Vite 将同源的 `/api` 转发给 FastAPI。 [App.tsx](../../../FRONT/src/App.tsx) · [accounts.ts](../../../FRONT/src/lib/accounts.ts) · [http.ts](../../../FRONT/src/lib/http.ts) · [vite.config.ts](../../../FRONT/vite.config.ts)

## 邮箱注册怎样创建账号

1. `LoginPage` 调用 `POST /api/accounts/registration-code`。后端规范化邮箱，检查 SMTP 配置，用 `secrets` 生成六位验证码，并将验证码与邮箱一起计算 HMAC 摘要。`registration_codes` 按邮箱记录摘要、发送时间和验证尝试次数。
2. 后端在工作线程里通过 SMTP 发信。同一邮箱至少间隔一分钟才能重发，验证码有效期为十分钟，一条验证码记录最多校验五次。SMTP 抛出发送错误时，后端删除本次对应的验证码记录。
3. `POST /api/accounts/register` 校验验证码。在同一个 PostgreSQL 事务中创建工作区和账号，再删除用过的验证码。注册成功后，接口立即建立普通登录会话并返回账号资料。 [accounts.py](../../src/gba_policy/api/accounts.py) · [store.py](../../src/gba_policy/accounts/store.py) · [security.py](../../src/gba_policy/accounts/security.py)

注册卡片曾在第一字符输入时收缩。旧判断 `sentEmail !== email` 在两个初始值都是空字符串时为假，开始输入后变成真，React 随即切走表单字段。现在 `codeSent` 要求已经发送到非空邮箱，且当前邮箱与发送时的邮箱一致。表单一直渲染同一组输入框，`codeSent` 只控制验证码字段和注册按钮能否使用。提示区预留高度，错误和成功提示可以在原位置替换。修改邮箱会清空已输入的验证码。 [LoginPage.tsx](../../../FRONT/src/pages/LoginPage.tsx) · [accounts.css](../../../FRONT/src/styles/accounts.css)

如果页面显示「注册邮件服务尚未配置」，先在 `smtp_settings()` 看 `SMTP_USER` 和 `SMTP_AUTH_CODE` 是否都已加载。前者是发件邮箱，后者是发件邮箱的 SMTP 授权码。填写注册表单时使用的是收件邮箱。`smtp_not_configured` 发生在尝试发信前，`smtp_send_failed` 表示已经进入发信逻辑并遇到异常。项目的本地设置从 `BACK/.env` 加载，改配置后由新启动的后端进程重新读取。 [mail.py](../../src/gba_policy/accounts/mail.py) · [config.py](../../src/gba_policy/config.py) · [.env.example](../../.env.example)

## Cookie 怎样关联账号和工作区

普通密码在 PostgreSQL 中保存为带独立盐值的 PBKDF2-HMAC-SHA256 摘要。登录时，后端从记录取出盐值，对本次输入重新计算摘要并比较。通过后，`create_session()` 生成随机令牌，数据库保存其 SHA-256 摘要与过期时间，明文令牌通过 `HttpOnly` Cookie 交给浏览器。退出时，后端删除对应会话记录并清除 Cookie。 [security.py](../../src/gba_policy/accounts/security.py) · [store.py](../../src/gba_policy/accounts/store.py) · [accounts.py](../../src/gba_policy/api/accounts.py)

```mermaid
flowchart LR
    A[浏览器携带会话 Cookie] --> B[require_user 校验令牌及有效期]
    B --> C[account_sessions 关联 accounts]
    C --> D[取出账号的 workspace_id]
    D --> E[按工作区列出会话]
    D --> F[校验指定会话或附件的归属]
```

`account_id` 标识账号，`workspace_id` 标识账号所拥有的工作区，`thread_id` 标识一段对话。后端从登录状态取工作区，再用请求中的会话 ID 查询归属。列表按这个工作区过滤，读取历史、修改标题、切换版本等入口还会调用 `authorize_thread()`。流式请求允许当前用户创建新会话，写入时的冲突更新也要求工作区相同。附件读取同时检查访问凭据和所属工作区。 [dependencies.py](../../src/gba_policy/accounts/dependencies.py) · [api/chat.py](../../src/gba_policy/api/chat.py) · [chat/service.py](../../src/gba_policy/chat/service.py) · [api/attachments.py](../../src/gba_policy/api/attachments.py)

## 设置怎样保存资料和语言

设置的三个分类共用一个页面，地址中的 `section` 决定显示哪组表单。个人资料和界面语言都使用 `PATCH /api/accounts/me`。该接口同时接收 `name` 和 `locale`，所以保存昵称时带上当前语言，保存语言时带上当前昵称。保存成功后，`App.tsx` 更新账号状态，`LanguageContext` 让使用 `useUi()` 的菜单和控件重新取对应语言文案。

头像由 `AvatarControl` 选择图片，前端以 `FormData` 上传。后端用 Pillow 校验格式和大小，统一裁成 128×128 的 WebP，写进 `accounts.avatar`。读取账号资料时，后端把图片转成可供浏览器使用的 Data URL。 [SettingsPage.tsx](../../../FRONT/src/pages/SettingsPage.tsx) · [AccountFields.tsx](../../../FRONT/src/components/AccountFields.tsx) · [uiLanguage.tsx](../../../FRONT/src/lib/uiLanguage.tsx) · [accounts.py](../../src/gba_policy/api/accounts.py)

## 每位用户的 DeepSeek Key 怎样进入问答

保存 Key 时，`PUT /api/accounts/me/deepseek-key` 校验输入格式，`store.set_api_key()` 调用 PostgreSQL `pgcrypto`，使用 `ACCOUNT_SECRET` 加密后写入 `accounts.api_key`。账号资料只读出 `has_api_key`，表示是否存有密文。这个状态用于展示配置进度，Key 是否有效要等实际调用 DeepSeek 时才能确定。

发起问答时，`chat_sse()` 先校验账号和会话归属，再按账号读取并解密 Key。进入流式生成器后，`use_request_credentials()` 把 Key 放入 `ContextVar`。它在当前异步执行上下文中生效，退出时通过 `finally` 恢复，因此并发请求可以各用各的凭据。`request_model()` 用这把 Key 创建 DeepSeek 模型，已有的 DeepSeek 联网搜索和文件解析也读取同一请求上下文。远端附件 ID 的缓存带有 Key 指纹，换 Key 时会重新判断能否复用。 [store.py](../../src/gba_policy/accounts/store.py) · [api/chat.py](../../src/gba_policy/api/chat.py) · [model_options.py](../../src/gba_policy/chat/model_options.py) · [tools.py](../../src/gba_policy/chat/tools.py) · [attachments/context.py](../../src/gba_policy/attachments/context.py)

这里可以对照三种凭据的用途。密码靠重新计算摘要验证，随机会话令牌靠摘要查找会话，DeepSeek Key 需要以原值发给模型服务，所以采用可解密的存储。`ACCOUNT_SECRET` 同时参与 Key 加密和注册验证码摘要的计算。更换该配置前，需要考虑已存 Key 和待用验证码。 [security.py](../../src/gba_policy/accounts/security.py) · [store.py](../../src/gba_policy/accounts/store.py)

## 管理员与原始账号如何区分

管理员从 `/admin` 登录，由 `/api/admin/login` 比对后端配置中的 `ADMIN_EMAIL` 和 `ADMIN_PASSWORD`。管理会话用独立的 `explore_admin` Cookie，发送范围是 `/api/admin`，数据库中的 `account_id` 为 `NULL`。普通入口使用 `explore_session`，普通会话关联实际账号。后台接口用 `require_admin()` 检查管理会话。如果两个入口配置了相同的邮箱和密码，持有这组凭据就能分别登录两个入口。 [accounts.py](../../src/gba_policy/api/accounts.py) · [dependencies.py](../../src/gba_policy/accounts/dependencies.py) · [store.py](../../src/gba_policy/accounts/store.py)

管理页提供资料编辑、密码重置、头像修改、Key 清除和账号删除。密码重置会删除该普通账号现有的登录会话。删除账号的 SQL 作用于 `accounts`，关联的登录会话由外键级联清理。会话和附件按工作区单独管理。 [AdminPage.tsx](../../../FRONT/src/pages/AdminPage.tsx) · [store.py](../../src/gba_policy/accounts/store.py)

原始账号由 `ensure_original_account()` 在数据库初始化后处理。指定邮箱尚未注册时，新建普通账号并直接关联旧工作区 `default_chat`。邮箱已有账号时，保留它自己的工作区，把旧工作区下的会话和附件归入该工作区，再更新初始昵称和密码。数据库只允许一个 `is_original = TRUE` 的账号。后续启动找到这条记录就结束初始化。后台用该字段标注原始账号，删除接口也检查它并返回 `409 original_account_protected`。 [pg_store.py](../../src/gba_policy/db/pg_store.py) · [bootstrap.py](../../src/gba_policy/accounts/bootstrap.py) · [store.py](../../src/gba_policy/accounts/store.py)

## 跟读练习

1. 从 `LoginPage.sendCode()` 跟到发信接口，再找到创建 `registration_codes` 记录的 SQL。说明发件配置错误、发送异常、验证码过期分别由哪一层发现。
2. 对照 `require_user()` 与 `authorize_thread()`。前一个函数回答「当前是谁」，后一个判断「这段会话是否属于当前工作区」。在历史查询和附件读取接口中分别标出它们检查的位置。
3. 在 `test_accounts_and_deepseek_credentials` 找到两个用户并发发起问答的部分，核对测试怎样比较两把 Key，怎样检查其中一个用户读不到另一人的历史。
4. 对照原始账号迁移测试里的 `registered=False` 和 `registered=True`。找出哪个分支直接绑定 `default_chat`，哪个分支修改数据归属，再核对重复初始化与删除保护的断言。 [test_accounts.py](../../tests/test_accounts.py)
