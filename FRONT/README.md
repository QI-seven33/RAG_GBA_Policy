# Explore 前端

粤港澳大湾区人才政策问答平台。品牌叫 **Explore**——大湾区的无限探索。现在有两块：讲清十一座城市的首页，以及一个独立成页的**政策问答工作区**（历史会话、重新生成、编辑重发、版本切换）。

参考目标是 Floema 一类品牌站的做法——暖纸底色、超大字级、全幅摄影、胶囊形的界面零件、克制的动效——但不复制它的素材与结构，而是换成「一湾十一城」的叙事。

## 本地运行

```powershell
cd E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy\FRONT
pnpm install
pnpm dev
```

访问 http://127.0.0.1:5173/ 。构建用 `pnpm build`，产物在 `dist/`。

依赖统一使用 `pnpm@11.5.0`，提交并维护 `pnpm-lock.yaml` 与 `pnpm-workspace.yaml`。不要混用安装器；`npm run typecheck`、`npm run build` 仅调用项目脚本。

## 页面结构

| 段落 | 组件 | 做什么 |
| --- | --- | --- |
| 首屏 | `components/Hero.tsx` | 十一座城市的影像漂浮在「一湾／十一城」背后，随指针与滚动产生视差 |
| 四城叙事 | `components/CityActs.tsx` | 香港、澳门、广州、深圳各占一屏，滚动时逐张覆盖上一张 |
| 跑马灯 | `components/Story.tsx` | 十一城名称横向流动，作为节奏分隔 |
| 十一城索引 | `components/CityIndex.tsx` | 编辑式目录，悬停浮出该城影像，点击直接带着问题进入问答 |
| 一二三十一 | `components/Story.tsx` | 用一个湾区、两种制度、三个关税区、十一座城市替代空洞的数字堆砌 |
| 宣言带 | `components/Story.tsx` | 整页唯一一块大面积颜色 |
| 入口 | `components/Entry.tsx` | 把问题写进地址，交给问答页 |
| 页脚 | `components/Footer.tsx` | 城市导航、影像许可、巨大水印字 |
| 站点外壳 | `App.tsx` + `lib/router.ts` | hash 路由：`#/` 首页、`#/chat` 问答、`#/policies` 政策库、`#/me` 我的 |
| 问答工作区 | `pages/ChatPage.tsx` | 左侧历史会话，右侧对话、依据与版本操作 |
| 未开放栏目 | `pages/PlaceholderPage.tsx` | 政策库、我的——写清楚将来放什么，不摆假数据 |

问答从首页的弹层改成了独立栏目：它要装历史、版本和将来的个人数据，弹层装不下。首页只负责把问题带过去（`#/chat?ask=…`），进入后地址里的 `ask` 会被消费并抹掉，避免后退时重复提问。

## 接入后端

对话默认请求 `http://127.0.0.1:8000`（后端在 `../BACK`）。改地址用环境变量：

```powershell
# .env.local
VITE_API_BASE=http://127.0.0.1:8000
```

代码分四层，各管一件事：

| 文件 | 职责 |
| --- | --- |
| `lib/chat.ts` | SSE 客户端与全部非流式接口：切帧、解析事件、`/api/chat/stop`、会话 CRUD、编辑重发 / 重新生成 / 版本读取与切换 |
| `pages/ChatPage.tsx` | 工作区状态机：列表、历史分页、流式一轮、分支操作、回读服务端 ID、提示条 |
| `components/ChatSidebar.tsx` | 历史会话：搜索、置顶、重命名、删除（二次确认） |
| `components/ChatThread.tsx` + `MessageItem.tsx` | 消息流、滚动跟随、载入更早、编辑框、版本切换控件 |
| `AnswerBody.tsx` + `SourceList.tsx` | 正文按 Markdown 渲染；政策依据按文件合并后列在正文下面 |

接的接口：

| 用途 | 接口 |
| --- | --- |
| 流式提问 / 停止 | `POST /api/chat/stream`、`POST /api/chat/stop` |
| 会话列表 / 搜索 / 改名 / 置顶 / 删除 | `GET /api/chat/threads`、`GET /api/chat/threads/search`、`PATCH /api/chat/thread/title`、`PATCH /api/chat/thread/pin`、`DELETE /api/chat/thread` |
| 历史消息（分页） | `POST /api/chat/history`（`limit` / `before`） |
| 编辑重发 / 重新生成 | `POST /api/chat/edit-resend`、`POST /api/chat/regenerate` |
| 版本 | `GET /api/chat/thread/{id}/versions`、`POST /api/chat/version/switch` |

几个和后端对齐的细节：

- **一轮对话的生命周期**：本地先插入提问与占位回答 → 收 SSE 增量渲染 → 结束后回读一次 `/api/chat/history`，把服务端的 `messageId` / `versionGroupId` 贴回本地。没有这一步，消息只有文本，编辑与重新生成都点不了。
- **编辑与重新生成是分叉**：后端先截断到目标提问并新建 hidden thread，把主会话的 active leaf 指过去；随后直接用同一套流式接口，但要带回响应里的 `human_version_group_id` / `assistant_version_group_id`，否则新消息会另起一组，版本线就断了。
- **版本控件挂在分叉的那一侧**：编辑会在「提问」上开分支（切换时整轮都换），重新生成会在「回答」上开分支。所以两边的消息都可能出现 `‹ 2/3 ›`。
- `thread_id` 由前端 `crypto.randomUUID()` 生成，后端见到新 id 会自己建会话；最后打开的会话记在 `localStorage`，刷新后接着读。
- `tool_result` 帧带 `sources`，界面单独列成「依据」。同一份文件的多个条款按文件合并，标题只出现一次；只有 `http(s)` 地址才做成外链——库里不少来源是文件名，点开只会 404。
- 点了停止会先 abort 本地流，再调 `/api/chat/stop`——只断连接的话服务端的图还会继续算。
- 后端未启动时说明「没有连上后端」，不伪造回答；某一轮没有正文时也会明确说出来，不留空白。

### 顺手补的两个后端问题

历史会话一接就暴露了两处，已改在 `BACK/src/gba_policy/chat/service.py`：

1. **刷新后依据消失**：检索结果在 checkpoint 里是 ToolMessage 的 `artifact`，`_flatten_messages` 原来直接跳过工具消息。现在把 artifact 里的 `sources` 挂到本轮最后一条回答上，历史接口也会带来源。
2. **一轮两条回答**：模型会先说一句「我会在本地政策库中检索」再给正式回答，前端拼成一个气泡，历史却拆成两条，导致物理 ID 对不上、重新生成点不了。现在同一轮里连续的 AI 消息合并成一条，ID 取最后一段。

## 设计系统

- **颜色**：纸 `#f3efe7`、墨 `#16150f`、苔绿 `#232d23`、青瓷 `#ccd9bd`、朱砂 `#bb3a24`。朱砂只用于强调，出现面积不到 1%。
- **字体**：标题用 Noto Serif SC 变量字体子集（`public/fonts/gba-serif.woff2`，约 258KB，按页面实际用字裁剪）；正文走系统中文字体（苹方／鸿蒙／微软雅黑）；拉丁字母与数字用 Manrope。
- **标点**：大标题一律不带行末标点，行中标点由 `CjkLine` 收掉全角空白。
- **影像**：所有照片统一加 `.graded` 色调（降饱和 + 轻微暖调），让不同来源、不同天气的照片落在同一个色彩家族里。

## 动效与性能

GSAP 只写 transform 与 opacity，不用 React state 逐帧刷新。四城段落靠 CSS `position: sticky` 完成堆叠。所有动画都包在 `gsap.matchMedia('(prefers-reduced-motion: no-preference)')` 里，减弱动态时退化为普通文档流。

### 滚轮：一格只推 72px，画面用插值追

浏览器的原生滚轮是「跳」的：Windows 上 Chrome 一格 `deltaY` 约 100px，而且是瞬移，中间没有帧。滚动驱动的动画也就跟着一格一跳，看着像掉帧——其实帧率没问题，是没有中间状态可画。

现在由 `src/lib/smoothScroll.ts`（Lenis）接管：滚轮只改目标位置，画面用插值追过去。三个旋钮都在 `scrollTuning` 里：

| 参数 | 值 | 作用 |
| --- | --- | --- |
| `wheel` | 0.72 | 一格滚轮走 72px（原生的 72%） |
| `lerp` | 0.11 | 每帧追 11% 的差距，约 0.35 秒走完一格 |
| `touch` | 1.6 | 触屏手指位移的倍数；触屏本身不做接管，走系统惯性 |

推进用的是 **GSAP 的 ticker**，滚动和补间在同一个时钟里，滚动驱动的动画不会慢一帧。同时把 `scrub` 从 `0.5~0.7` 改成 `true`：缓动已经在 Lenis 里做过一次，ScrollTrigger 再加一层阻尼会让画面明显落在指针后面。

减弱动态时不启动 Lenis，页面退回原生滚动，锚点仍用原生 `scroll-behavior: smooth`。

第一版很卡，原因不在 GSAP 的补间数量，而在三处浏览器的重活，现在都拆掉了：

1. **全屏颗粒层**：`body::after` 是 `position: fixed` + `mix-blend-mode: multiply`，等于要求合成器每帧把整个视口重新混合一次。删掉，颗粒只留给需要的色块。
2. **图片上的 CSS filter**：调色原本是 `.graded` 的一层 `filter`，全屏照片一边缩放一边重新过滤镜，等于每帧重新栅格化一张 2560px 的图。现在调色烘进文件（`scripts/grade-photos.py`），页面里没有任何 filter，照片最长边压到 1920。
3. **`backdrop-filter`**：顶栏和胶囊的实时模糊，下方内容一动就要重算。改成不透明度更高的实色，视觉几乎一样，代价归零。

影像的滚动视差也从「缩放」改成「只位移」：缩放是静态的 1.12，位移只在预留的余量里移动，合成器不需要重新画。

全屏图不再写 `will-change: transform`。四张 1613×1008 的图各占一层常驻图层，等于一百多兆纹理，只有位移时才需要提升，交给浏览器自己决定。

首屏的跟随效果重做了：原来十一张卡片各自 `quickTo` 跟指针，互相打架、也各自占一层。现在指针只推动 **整片影像场**（每帧一个 transform），卡片本身改成各自缓慢漂浮（CSS `@keyframes`，跑在合成器上）。

### 四城叙事的停顿

四段全屏影像都是 `sticky` 吸顶，如果首尾相接，上一张刚满屏、下一张就已经在往上推，滚轮一动就换一张，永远停不住。所以段与段之间插了 `.act-hold`（62svh，手机 42svh）的空白：它被前一张图完整盖住、看不见，但把下一张到达的时间推后半屏多一点。

节奏按滚轮格数配（一格 72px）：

| | 距离（视口 900px） | 格数 |
| --- | --- | --- |
| 切换过程 | 100svh = 900px | 12.5 |
| 静止停留 | 62svh = 558px | 7.8 |
| 一张照片合计 | 1458px | 约 20 |

想让照片多停一会儿，只调 `.act-hold` 的高度，不要动滚动速度——改速度会把整页一起改掉，改停留只影响这一段。

改这一块时容易踩的一点：段落必须有 `background`（这里是 `--ink`）。否则下一段往上升、而它的图还没解码时，会透出上一张照片和上一段的文字。

## 验证

验收截图与核查记录在 `design-validation/chat-workspace/`（问答工作区）与 `design-validation/floema-rework/`（首页）。几个环境上的坑记在这里，省得下次重踩：

- 无头浏览器不会推进 GSAP 的入场时钟，带不动画截图首屏是空的。核布局时统一加 `--force-prefers-reduced-motion`，此时页面直接呈现动画结束态。
- headless 的 `--window-size` 宽度有下限（约 500px），直接截 390px 只会得到一张被裁掉右边的图。手机端要用定宽 iframe 渲染。
- headless 的 `--screenshot` 不认 `window.scrollTo`（页面里滚不动），而且在虚拟时间下图片解码常常赶不上，会拍出一张「有圆角空框、没有照片」的图。**这不是页面 bug**。要看滚动后的真实画面，走 CDP：`Page.navigate` → 真实的 `WheelEvent` 推滚轮 → `Runtime.evaluate` 读 `scrollY` → `Page.captureScreenshot`。同一条路也能验证滚轮倍率：一格 100 的 `deltaY` 最终停在 72。
- 首屏那十一张卡片，圆角、裁切、投影都挂在 `.chip-move`（会漂浮的那一层）上，`.chip` 只负责定位和角度。反过来做的话，图片一动就会从静止的裁切框里露出来，看着像一圈米色描边。

## 素材

- `public/explore-assets/`：12 组当前使用的本地 WebP 多尺寸照片、Manrope 字体与许可。
- `public/explore-assets/SOURCES.md`：完整署名与许可链接。
- `scripts/subset-serif.py`：按实际用字重新生成标题字子集。新增文案后如果出现缺字，跑一次即可。
- `scripts/grade-photos.py`：把新照片统一调色并导出 1920/1200/640 三档，同时回写 `content.ts` 里的宽度。换图后跑一次，页面上不需要挂 filter。

Floema 仅用于构图与动效节奏研究，未使用其图片、标志或源代码。

## 版本

- `design-archive/photo-originals-20261106/`：保留调色前原图，供素材处理流程使用；经明确授权移除过期首页源码快照。
- `design-validation/floema-rework/`：保留当前轮 `v4-*.png`、`desktop-*.png`、`mobile-*.png` 与验证说明。
- `design-validation/homepage-design-audit.json`、`design-validation/homepage-verification.json`：保留首页审计与核查记录。
- `cleanup-manifest.txt`、`cleanup-report.md`：本次清理的逐文件清单与验收报告。


