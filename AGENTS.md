# Agent 目的与职责

维护一个可验证、可恢复、适合小团队自建部署的真实 AI 数据工作台。Agent 的职责是实现真实业务闭环、保护证据与历史、验证实际应用，并同步开发文档；本文件不是自动启用子 Agent 的配置。

## 项目地图
- `backend/app/`：FastAPI、认证、官方模型接口、业务服务及持久化 Worker。
- `backend/migrations/`：Alembic 数据库升级。
- `backend/tests/`：测试专用数据与 HTTP 替身，不得进入业务运行路径。
- `frontend/src/`：React 工作台；数据来自同源 `/api/v1`。
- `docs/`、`openspec/`：开发设计与行为规格。

## 不可违反的边界
- 禁止业务 Mock、seed 导入、离线生成回答、虚构引用、虚构指标或假成功。无配置、无数据、失败和未验证必须明确呈现。
- 官方 API 回答不是平台网页端回答；用户导入来源不等于独立真实性认证。保存来源、模型、原文、时间和分析版本。
- 密钥仅通过服务端环境变量或密钥文件配置；不得返回浏览器、写入数据库、日志、文档或仓库。不要读取或打印真实密钥。
- 任务执行、分析及健康状态三维分离；attempt 和分析留历史；指标只使用当前有效证据。不能用旧成功结果掩盖当前失败。
- 服务器必须执行权限与 CSRF 校验；不信任 UI 禁用按钮。普通用户不能指定外部 API 端点。
- 不擅自删除历史数据、重置数据库、覆盖用户改动、提交、推送或发布。生产恢复、外部付费调用和共享系统变更需要明确授权。
- 测试 HTTP 替身只能存在于测试目录，不能作为运行时 fallback。

## 开发与验证
- Windows 后端：`cd backend && .venv/Scripts/python -m pip install -r requirements.txt`。
- 升级数据库：在 `backend` 中执行 `.venv/Scripts/python -m alembic upgrade head`；生产升级前备份。
- API：在 `backend` 中执行 `.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`。
- Worker：在 `backend` 中执行 `.venv/Scripts/python -m app.worker`。
- 前端：`cd frontend && npm ci && npm run dev -- --host 127.0.0.1`。
- 测试：在 `backend` 中执行 `.venv/Scripts/python -m pytest tests -q`；前端执行 `npm run build`。
- Linux 使用 `python` 替代 Windows 虚拟环境路径，依照 README 配置环境。
- UI 改动必须启动应用并用浏览器验证主流程、空状态、失败和权限边界，查看截图与控制台。测试通过不等于真实外部接口或生产部署已经验收。
- PostgreSQL、多 Worker 和备份恢复需单独实测；没有密钥或容器引擎时如实记录阻塞项。

## 文档同步
改动接口、数据模型、配置、指标、权限、队列或启动方式时，同步更新根目录和前后端 README、`docs/design-2026-12-24.md` 及受影响的 OpenSpec。依赖和部署选型变化同步 `docs/borrowing-decisions.md`。只写实际实现及真实验证结果，不把计划项写成已完成。
