# 基于 RAG 的粤港澳大湾区人才政策智能问答平台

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
| `#/chat` | 政策问答工作区：历史会话、流式回答、政策依据、编辑重发、重新生成、版本切换 |
| `#/policies` | 政策库（未开放，占位说明） |
| `#/me` | 我的（未开放，占位说明） |

首页底部的问题输入框和「开始对话」按钮都会带着问题跳到 `#/chat?ask=…`。前后端接口说明见
[FRONT/README.md](FRONT/README.md) 的「接入后端」一节。
