# 后端开发说明

FastAPI + SQLAlchemy + Alembic；团队部署 PostgreSQL，本地测试可 SQLite。运行时只调用真实接口或导入原文，没有 Mock/回放 fallback。

## 启动

在 `backend` 中：

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m app.cli migrate
.venv/Scripts/python -m app.cli create-admin --username 你的账号
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
# 独立终端
.venv/Scripts/python -m app.worker
```

Linux 使用 `.venv/bin/python`。管理员密码在终端输入，不提供默认账号；如需非交互初始化，用服务端临时 `WORKBENCH_ADMIN_PASSWORD_FILE`，完成后删除配置，不把密码写到命令行或日志。

`python -m app.cli migrate` 执行固定 Alembic 升级并初始化官方平台字典。应用启动不自动建表或替换数据库。`AUTO_MIGRATE=1` 仅供显式本地便利使用，多进程/生产使用独立迁移步骤。旧记录原样保留、来源标记 legacy；旧未完成闭包任务无法重放，迁移明确标失败。恢复旧版本需使用已验证备份，不做破坏性 downgrade。

## 模块

| 文件 | 职责 |
|---|---|
| `config.py` | 环境/密钥文件读取、生产约束、时区/超时/限额 |
| `database.py`、`migrations/` | 引擎、升级和平台字典 |
| `auth.py`、`schemas.py` | Argon2、会话/CSRF/权限与输入校验 |
| `providers.py`、`connectors.py`、`analyzer.py` | 官方平台协议、脱敏错误、有界 HTTP 重试、真实分析与证据校验 |
| `services.py` | SQL 聚合/分页、业务计划/导入、状态和巡检修复 |
| `jobs.py`、`worker.py` | 持久化队列、原子领取、租约心跳、限额、定时任务 |
| `imports.py` | CSV/JSON 预校验及逐行错误 |
| `cli.py` | 显式数据库迁移与管理员初始化 |

## 权限与会话

管理员可管理账号、平台开关及业务操作；操作员可配置业务、导入、执行/修复；只读可查看及导出。所有业务接口要求登录，健康接口例外。写请求携带 `X-CSRF-Token`（登录或 `/auth/me` 返回），Cookie `workbench_session` 是 HttpOnly。生产必须 Secure Cookie 与 HTTPS，SameSite strict。

登录失败统一返回，不暴露用户名是否存在；15 分钟内单账号 5 次/单客户端 30 次尝试限制。账号禁用、权限或密码修改撤销会话；不能删除最后一名有效管理员。没有开放注册。

## API（`/api/v1`）

| 方法 / 路径 | 行为 |
|---|---|
| `GET /health` | DB 存活与最近 Worker 心跳，不调用付费接口 |
| `POST /auth/login`、`GET /auth/me`、`POST /auth/logout` | 会话管理 |
| `GET/POST /users`、`PUT /users/{id}` | 管理员账号管理 |
| `GET /meta` | 真实品牌、产品、资产、问题、平台配置 |
| `POST /brands,/products,/assets,/intents`、对应 `PUT /{id}` | 业务管理；历史资产/问题仅可归档 |
| `GET /settings`、`PUT /connectors/{code}` | 无密钥配置状态、平台开关与调用计数 |
| `GET/POST /plans`、`PUT /plans/{id}` | 计划配置；创建默认暂停 |
| `POST /plans/{id}/execute` | `{confirm:true}`，批量创建当日真实任务/Job |
| `POST /imports/preview` | multipart `file`，只校验不写入 |
| `POST /imports` | multipart `file,confirm=true,analyze=false/true`，返回 202 Job |
| `GET /overview` | SQL 聚合、按平台/品牌比较 |
| `GET /tasks`、`GET /tasks/{id}` | SQL 分页/筛选与完整证据历史 |
| `POST /tasks/{id}/reanalyze,/retry` | `{confirm:true}`，返回 202 Job；不接受 mode |
| `POST /inspections/run` | 按实际 UTC 时间巡检，返回 202 Job，不注入模拟时钟 |
| `GET /incidents`、`POST /incidents/{id}/resolve` | 查询；`{action: retry_collect/reparse/mark_invalid/resync_snapshot}` 异步修复 |
| `GET /jobs`、`GET /jobs/{id}`、`POST /jobs/{id}/retry` | 执行记录与确认重试 |
| `GET /audit-logs` | 实际用户和操作前后状态 |
| `GET /exports/tasks.csv` | 按筛选导出原文与分析摘要，最多 5000 行、防 CSV 公式注入 |

响应错误统一 `{code,message,detail}`；参数错误不带原始密码/请求输入，异常不返回提供商原始错误或连接串。响应带 `x-request-id`，日志只记录请求方法、状态、ID、耗时，不记原文/密钥。生产关闭交互文档。

列表 `page>=1`、`page_size<=200`；任务/总览筛选 `brand_id,product_id,platform,date_from,date_to`；任务增加 `execution_status,analysis_status,health_flag`。分页默认 20。

## 导入格式

CSV 首行表头或 JSON 数组，UTF-8，默认最大 5 MB。记录必填 `asset_id,intent_id,platform,business_date,raw_answer,collected_at,source_label`；可选 `source_url,citation_urls,provider_model`。`collected_at` 必须带时区；原文非空、不超过 200000 字符；引用为 HTTP(S) URL 数组，CSV 中此字段是 JSON 字符串。记录引用配置必须存在且启用，拒绝未来采集时间、预制分析/指标等额外字段。

每批限制为 `min(IMPORT_MAX_ROWS,MAX_BATCH_TASKS)`，默认 100。预校验给行号及字段错误；任何无效行都拒绝整批。确认只说明提交者保证来源，不构成独立认证。分析未配置时允许只导入原文，不能声称完成分析。重复记录按完整规范化记录 hash 去重；原文不同形成独立记录，不覆盖历史。

## 队列与恢复

API 只提交可序列化 Job，不在 API 内创建线程执行。Worker PostgreSQL 用 `FOR UPDATE SKIP LOCKED` 和平台事务锁领取，SQLite 仅单 Worker 开发使用。任务的 active_key 唯一，避免同对象并行执行；API 重启不取消 Job。

租约默认 120 秒，每 1/3 租约周期续约。过期可重领最多 3 次；过期执行拒绝写入结果。采集开始先落 running attempt，网络调用不持有业务长事务；失败保留错误 attempt；成功原文独立保存，分析失败可仅重解析。真正的提供商请求可能在崩溃时重复计费，不承诺跨系统 exactly-once。

默认每工作流平台日请求上限 200、同时执行 1、批量任务 100。每次 HTTP 重试也预约一次调用额度。外部 429 尊重 Retry-After，长冷却不忙等重试；401/403、结构错误不重试。分析请求使用管理员服务端配置的 HTTPS 端点，用户不能上传任意端点 URL。

每日计划按 `BUSINESS_TIMEZONE` 生成，业务键包含问题，默认巡检间隔 15 分钟。逾期按业务日期 T+2 12:00 转 UTC 判定；尚未到调度时间的任务不判漏采。导入历史数据也使用真实业务截止，不使用最大业务日加二的演示时钟。

## 其他配置

- `LLM_TIMEOUT_SECONDS=60`、`LLM_MAX_RETRIES=2`（允许 0–5）。
- `SESSION_HOURS=12`、`WORKER_POLL_SECONDS=2`、`JOB_LEASE_SECONDS=120`、`MAX_JOB_ATTEMPTS=3`。
- `UPLOAD_MAX_BYTES=5242880`、`IMPORT_MAX_ROWS=1000`、`INSPECTION_MINUTES=15`。
- 生产要求强 PostgreSQL 凭证、HTTPS 和 `COOKIE_SECURE=true`；数据库不暴露公网。

密钥变量与模型配置详见根 README。运行时只检查配置存在，不在健康接口测试密钥或消耗费用。

## 测试与验收

`.venv/Scripts/python -m pytest tests -q`。43 项自动化通过（真实性、证据、权限、导入、幂等、租约恢复、来源隔离和旧表迁移）；测试默认禁止外部 HTTP，仅测试中使用 HTTP 替身。不要将其当成真实模型实测。旧样本在 `tests/legacy/` 仅供历史回归。

本次尚未验收真实官方调用、PostgreSQL 并发、容器构建和 pg_dump/pg_restore；这些需要密钥、费用授权与 Docker 引擎。生产备份与恢复脚本见根 `scripts/`；只恢复到独立新库，不能通过清空生产库排障。
