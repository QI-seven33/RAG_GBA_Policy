# 基于 RAG 的粤港澳大湾区青年就业政策智能问答系统的设计与实现

后端位于 `BACK`，前端位于 `FRONT`，使用 React + TypeScript + Vite。数据库由根目录 `compose.yaml` 管理。

```powershell
cd E:\SOME_SEVEN_PROJECT-57\RAG_GBA_Policy
docker compose up -d --wait
cd BACK
uv run python main.py
```

本机 Docker 命令如果还没有加入 PATH，可使用：

```powershell
& "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe" compose up -d --wait
```

完整开发说明见 [BACK/README.md](BACK/README.md)，迁移对照见 [BACK/docs/migration.md](BACK/docs/migration.md)。

## 前端

在 `FRONT` 目录运行 `pnpm dev`，访问 http://127.0.0.1:5173 。首次安装使用 `pnpm install`。

前端分两个栏目，用 hash 路由切换：

| 地址 | 页面 |
| --- | --- |
| `#/` | 「一湾十一城」展示首页 |
| `#/chat` | 政策问答工作区：历史会话、流式回答、参考来源、编辑重发、重新生成、版本切换 |
| `#/policies` | 政策库（占位，暂无入口） |
| `#/me` | 我的（占位，暂无入口） |

问答页按网页布局排：没有顶栏，侧栏贴着窗口左缘、只用一条发丝线与正文分开；侧栏顶部只有「收起 / 搜索」两个图标加一整行「新对话」，搜索点开是居中浮层，底部只有一个设置入口；正文顶上是一条横贯主区的标题栏（标题靠左，底边一条发丝线通到窗口两边），下面是一列 960px 的居中栏，会话正文不画框、文字直接顶到输入卡左右两条边上；滚动条贴窗口右边，轨道不填色、只留一枚圆角拇指。只有输入卡带边和一层很淡的落影。桌面端侧栏（264px）可整列收起，收起后开关钉在窗口左上角；窄屏是抽屉。视觉细节见
[FRONT/design-validation/ui-white](FRONT/design-validation/ui-white/README.md)。

首页底部的问题输入框和「开始对话」按钮都会带着问题跳到 `#/chat?ask=…`。前后端接口说明见
[FRONT/README.md](FRONT/README.md) 的「接入后端」一节。

## 青年就业资料与评测

当前活动语料已缩为20份试点资料，官方来源、有效性和覆盖限制见 [核验清单](BACK/data/collection_review.md)，结构问题见 [例外记录](BACK/data/exceptions.md)。本次未执行入库；原切分逻辑保留。当前24问仅作开发冒烟检查；旧100份/132问题库及成绩已标记为历史，不沿用为20份试点成绩。首页入口只将问题填入输入框，用户确认后发送。品牌仍为Explore，毕业材料暂不调整。


当前试点状态与旧资料归档位置见 [资料入口](BACK/data/README.md)。
