# 基于 RAG 的粤港澳大湾区人才政策智能问答平台

后端位于 `BACK`，前端预留目录 `FRONT` 保持原样。数据库由根目录 `compose.yaml` 管理。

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
