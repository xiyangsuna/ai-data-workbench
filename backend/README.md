# AI 数据采集与分析工作台 — 后端

FastAPI + SQLAlchemy，默认 SQLite 零依赖可跑，`DATABASE_URL` 可切 PostgreSQL。
设计依据：`../docs/design-2026-12-24.md`（口径 §2、API §6、巡检 §7、幂等 §8）。

## 启动

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000/docs 查看 OpenAPI
```

首次使用：`POST /api/v1/imports/seed`（body `{}`）加载 `seed_all.json`
（3 品牌 / 9 产品 / 12 资产 / 12 意图 / 3 平台 / 4 日期 = 144 逻辑任务，
埋入 missing / collect_failed / stuck / duplicate / 无分析 / 证据无效 / 快照差错等异常）。
重新生成 seed：`python scripts/generate_seed.py`（确定性生成，同输入同文件）。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./workbench.db` | 切 PG：`postgresql+psycopg://user:pass@host:5432/dbname` |
| `ANALYZER_MODE` | `mock` | 默认解析模式 `mock` / `live` |
| `LLM_API_KEY`（或 `OPENAI_API_KEY`） | 无 | Live 解析密钥，只走环境变量，不入库不进仓库 |
| `LLM_BASE_URL`（或 `OPENAI_BASE_URL`） | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `LLM_MODEL`（或 `OPENAI_MODEL`） | `gpt-4o-mini` | Live 模型名 |
| `STUCK_THRESHOLD_MINUTES` | `30` | 巡检卡住判定阈值 |
| `JOBS_SYNC` | 关 | `1` 时 job 同步执行（测试用）；默认后台线程异步 |

无密钥时 Live 请求返回 `503 live_not_configured`，不冒充真实调用；Mock 结果在
`analysis_result.mode/model_name` 明确标识。

## 接口清单（前缀 `/api/v1`，错误格式 `{code, message, detail}`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | DB 连通、解析模式、Live 是否配置 |
| POST | `/imports/seed` | 加载 seed，异步 job，202；默认以 seed 内容 hash 幂等 |
| GET | `/jobs/{job_id}` | 异步 job 状态/进度/结果（前端轮询） |
| GET | `/overview` | 总览：expected/valid_done/abnormal/完成率/提及率/推荐率 + 按平台/品牌对比；参数 `brand_id/product_id/platform/date_from/date_to` |
| GET | `/tasks` | 任务列表：同上筛选 + `execution_status/analysis_status/health_flag`，分页 `page/page_size` |
| GET | `/tasks/{id}` | 详情：原始回答、当前分析、证据、引用、全部 attempt、incident |
| POST | `/tasks/{id}/reanalyze` | 重新解析，异步 job；body `{mode: mock\|live}` |
| POST | `/tasks/{id}/retry` | 补采/重试，异步 job；新 attempt 追加并自动解析闭环；已采集返回 409 |
| POST | `/inspections/run` | 运行巡检（9 规则），异步 job；body 可选 `{as_of}` 模拟时钟，默认最大业务日+2 |
| GET | `/incidents` | 异常列表，参数 `type/status` + 分页 |
| POST | `/incidents/{id}/resolve` | 修复：`retry_collect` / `reparse` / `mark_invalid` / `resync_snapshot`，返回修复前后状态并写审计 |

写操作支持 `Idempotency-Key` 头：同 key 返回同一 job，不重复执行、不产生重复 attempt。

## 口径（与设计 §2 一致）

- 完成率 = 有效完成 / 应有任务；有效完成 = collected + analyzed + 证据校验通过。
- 提及率 = 提及的有效完成数 / 有效完成数（无有效完成为 `null`，不显示 0%）；推荐率同理。
- 三维状态分离：`execution_status` / `analysis_status` / `health_flags`，非法迁移返回 409。
- attempt 只追加不覆盖；指标按当前有效 attempt + 当前有效分析实时聚合。
- 证据校验：`evidence_text` 必须是原始回答子串（归一化空白），`citation_urls`
  必须是采集来源子集；校验失败保留 `evidence_invalid` 状态，不编造降级结果。

## 数据源与连接器

平台（ChatGPT/Gemini/Perplexity）仅为维度标签，**不爬取第三方平台**。
采集走可插拔接口 `app/connectors.py` 的 `Collector` 协议，默认实现
`OfflineReplayCollector`（离线回放 seed 预置补采输入）；接真实数据源时实现协议并
注册到 `REGISTRY`，服务层不改。

## 所用开源库（借用清单）

| 库 | 用途 | 许可证 |
|---|---|---|
| FastAPI | Web 框架 / OpenAPI | MIT |
| Starlette（FastAPI 依赖） | ASGI 基础 | BSD-3-Clause |
| Pydantic | 请求体校验 | MIT |
| SQLAlchemy | ORM，SQLite/PostgreSQL 同模型（JSON/JSONB variant） | MIT |
| Uvicorn | ASGI 服务器 | BSD-3-Clause |
| httpx | Live 模式 OpenAI 兼容 API 调用 | BSD-3-Clause |
| psycopg | PostgreSQL 驱动（切 PG 时用） | LGPL-3.0 |
| pytest | 测试 | MIT |

业务逻辑（状态机、巡检规则、指标口径、Mock 解析、seed 生成）为本项目自研薄层，
未引入多 Agent 框架 / 消息队列 / 搜索引擎。

## 测试

```bash
python -m pytest tests -q
```

按三重点组织：`test_state_correctness.py`（状态正确：口径分母、非法迁移 409、幂等）、
`test_evidence_traceability.py`（证据追溯：子串/引用子集校验、重解析留痕）、
`test_fault_recovery.py`（故障恢复：巡检 9 规则、修复闭环、巡检幂等、重启持久化）。
