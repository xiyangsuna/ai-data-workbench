# AI 数据采集与分析工作台

面向小团队自建部署的真实数据工作台：官方 API 采集或用户导入原始回答 → 真实模型分析 → 原文证据核验 → 指标与异常 → 可追溯修复。

## 数据真实性

- 运行时没有 Mock 分析、seed 导入、离线回答生成或假引用。未配置、没有数据或调用失败均明确显示，不假装完成。
- 采集支持 OpenAI Responses API、Gemini generateContent、Perplexity Chat Completions；平台维度代码分别为 `chatgpt`、`gemini`、`perplexity`。**官方 API 回答不是 ChatGPT 等网站实际页面上的回答**。
- 分析使用配置的 OpenAI 兼容 Chat Completions 接口，验证结构、原文子串、引用子集与结论逻辑，不编造降级结果。
- 用户导入记录保留提交者声明的来源；系统不独立认证其平台真实性。只导入原文，不接受预制分析结论或指标。
- 升级保留历史数据，将旧记录标为 `legacy`，默认真实任务列表/指标不包含这些记录。旧样本仅在 `backend/tests/legacy/`，不进入应用运行路径。

## 当前功能

- 管理品牌、产品、监测资产与问题；有历史的资产/问题只允许归档，不改变原始监测语义。
- 配置状态与平台启停；API 密钥只在服务器环境变量或密钥文件保存，不从浏览器接收、不写业务数据库。
- 监测计划默认暂停，确认后立即执行或每天执行；按资产、问题、平台、业务日期去重，显示批量任务数。
- CSV/JSON 原文预校验与确认导入，逐行错误、整批失败不落半截、重复记录幂等；可选择真实分析，未配置时可只导入原文。
- 任务原文、实际模型、来源、引用、响应 ID、耗时、提供商 usage、历次采集与分析；只有提供商返回的字段才展示。
- 数据库持久化队列与独立 Worker；租约心跳、过期有界恢复、平台并发和每日请求上限；执行记录跨页面与重启保留。
- 真实时钟巡检、异步补采/重新分析/标无效/快照重同步；实际登录用户审计。
- 管理员、操作员、只读角色；Argon2 密码、HttpOnly 会话、CSRF、登录限速、账号禁用/权限变更立即撤销会话。
- 数据库分页筛选与聚合，按筛选导出任务 CSV，防公式注入；URL 页面与详情直达。

## 本地开发（Windows Git Bash）

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m app.cli migrate
.venv/Scripts/python -m app.cli create-admin --username 你的账号
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

初始化管理员时在终端输入至少 12 字符密码，没有默认账号密码。Linux/macOS 使用 `.venv/bin/python`。

另外两个终端：

```bash
cd backend
.venv/Scripts/python -m app.worker
```

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

页面 `http://127.0.0.1:5173`，开发 API 文档 `http://127.0.0.1:8000/docs`。Vite 的 `/api` 代理到后端；需要覆盖时设置 `VITE_API_TARGET`。本地 SQLite 仅适合单 Worker 开发，团队部署使用 PostgreSQL。

## 接口密钥与配置

配置在 **API 和 Worker 相同的服务端环境** 中，修改后重启两者。程序不会自动读取本地 `.env`；Compose 通过 `env_file` 注入。

| 变量 | 用途 |
|---|---|
| `DATABASE_URL` | 本地默认 `sqlite:///./workbench.db`；生产必须 PostgreSQL |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | OpenAI 采集；默认模型 `gpt-4o-mini` |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | Gemini 采集；默认模型 `gemini-2.5-flash` |
| `PERPLEXITY_API_KEY` / `PERPLEXITY_MODEL` | Perplexity 采集；默认模型 `sonar` |
| `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` | 统一真实分析；密钥/模型可默认取 OpenAI 配置 |
| `BUSINESS_TIMEZONE` | 默认 `Asia/Shanghai`，计划与业务日期口径 |
| `MAX_BATCH_TASKS` / `DAILY_CALL_LIMIT` / `PLATFORM_CONCURRENCY` | 默认 100 / 200 / 1，保护真实 API 用量 |
| `APP_ENV` / `COOKIE_SECURE` | 生产用 `production` / `true`，必须 HTTPS |

密钥和数据库连接串可用 `变量名_FILE` 指向挂载文件，不能同时设置变量值和文件。不要在聊天、日志或仓库中粘贴密钥。实际模型的可用性、调用权限和费用由提供商账号决定；配置存在不等于完成真实调用验收。

## 团队自建部署

1. 启动 Docker 引擎，复制 `.env.example` 为不入库的 `.env`，填写强数据库密码并同步 `DATABASE_URL`，配置你已有的接口密钥。
2. `docker compose config --quiet` 检查配置，`docker compose up -d --build` 启动 PostgreSQL → 迁移 → API/Worker → 前端。
3. `docker compose exec api python -m app.cli create-admin --username 你的账号` 初始化管理员。
4. Compose 默认只把前端 `8080` 绑定到本机 `127.0.0.1`；数据库、API 不映射宿主机端口。**必须在前面配置 HTTPS 反向代理/TLS，再让团队访问**。生产 Cookie 是 Secure，不能把纯 HTTP 当作生产登录验收。
5. 只在本机临时验证容器 HTTP 登录时，可改 `APP_ENV=development`、`COOKIE_SECURE=false`，但保留 PostgreSQL；不能对外按此配置运行。

API 和 Worker 非 root、只读根文件系统、有心跳和健康检查；反向代理托管生产构建。镜像尚未做不可变 digest 固定或部署锁版本，发布前应固定审核版本。升级前备份，停止任务消费，执行迁移后再启动；不要用 `down -v` 或清库来解决问题。

```bash
bash scripts/backup.sh /已存在的备份目录
bash scripts/restore.sh /备份文件.dump restore_acceptance --confirm-new-database
```

恢复脚本只创建新的 `restore_` 前缀库，拒绝覆盖业务库。定期备份、异地保存、保留周期和恢复演练仍需部署方安排。

## 指标口径

- 应有任务：当前筛选下实际生成/导入的任务，无固定条数。
- 有效完成：当前 attempt 成功采集、当前最新真实分析通过校验且任务未标无效；不能用旧成功分析掩盖新失败。
- 完成率 = 有效完成 / 应有任务。提及率、推荐率分母均为有效完成；无有效完成显示 `—`。
- 用户标无效保留任务与证据、仍计入应有分母，不计入有效完成和异常待办。旧 `legacy` 记录不进入真实统计。
- 每个工作流平台的每日调用上限统计该工作流发起的外部请求，包含采集、随后的分析及 HTTP 重试，不是 Token 或金额预算。崩溃恢复是至少一次执行语义，**不能保证外部 API 绝对只计费一次**。

## 验证与边界

```bash
(cd backend && .venv/Scripts/python -m pytest tests -q)
(cd frontend && npm run build)
```

截至本次改造，后端自动化 43 项通过、前端类型检查与生产构建通过，Compose 配置与备份脚本语法通过；旧 SQLite 副本迁移保留 144 条并全部标记 `legacy`。测试 HTTP 替身只在测试目录，不能作为真实调用验收。

本机未配置接口密钥、Docker 引擎未运行，因此**真实平台调用、PostgreSQL 并发、容器构建运行与备份恢复尚未验收，不能声称已可上线**。需要填写现有密钥并确认小额调用费用、启动 Docker 后继续验证。隔离浏览器已验证正确/错误登录、业务配置、未配置接口禁用、导入逐行错误与执行记录、原文详情直达与刷新、只读权限、审计与退出；验收样例只在隔离数据库，未写入业务主库。

未实现：网页端自动采集、多租户 SaaS、账单计费、SSE 实时推送、邮件/Webhook 告警、SSO/MFA、备份自动轮换、跨库自动搬迁和大规模压测。失败任务由人工确认重试；Worker 仅自动恢复过期租约，瞬时 HTTP 错误做有界重试。

开发说明见 `backend/README.md`、`frontend/README.md`、`docs/design-2026-12-24.md`；Agent 目的与开发规则见根目录 `AGENTS.md`。
