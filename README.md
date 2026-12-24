# AI 数据采集与分析工作台

> 笔试 MVP：监测品牌/产品在多个 AI 平台回答中的表现。**三重点：状态正确、证据追溯、故障恢复。**

| 项 | 值 |
|---|---|
| 后端 | Python 3.12 + FastAPI + SQLAlchemy（SQLite 默认，`DATABASE_URL` 切 PostgreSQL） |
| 前端 | React + Vite + TypeScript，白底 |
| 数据 | 模拟 seed：3 品牌 / 9 产品 / 12 资产 / 12 意图 / 3 平台 / 4 日期 = 144 逻辑任务（埋异常） |
| AI | Mock 确定性解析 / Live OpenAI 兼容 API，同接口同校验，页面明确标识 |
| 测试 | 后端 21 passed（状态正确 8 / 证据追溯 6 / 故障恢复 7） |

## 架构

```mermaid
flowchart LR
  UI[React 工作台] -->|/api/v1| API[FastAPI]
  API --> JOB[异步 Job 队列]
  API --> DB[(SQLite / PostgreSQL)]
  JOB --> COL[Collector 离线回放]
  JOB --> ANA[Analyzer Mock/Live]
  JOB --> INS[巡检 9 规则]
  ANA -->|证据校验| DB
  INS -->|incident + 审计| DB
```

## 状态机（三维分离）

```mermaid
stateDiagram-v2
  pending --> running --> collected
  running --> collect_failed --> running
  running --> stuck --> running
```

分析维度：`not_started → analyzing → analyzed / analysis_failed / evidence_invalid`；健康标记 health_flags 独立多选。非法迁移返回 409。

## 指标口径

| 指标 | 定义 |
|---|---|
| 完成率 | 有效完成 / 应有任务（144） |
| 提及率 | brand_mentioned 的有效完成 / 有效完成（无有效完成显示 —） |
| 推荐率 | recommended 的有效完成 / 有效完成 |
| 有效完成 | 采集成功 + 分析成功 + 证据校验通过 |

## 巡检与恢复

```mermaid
flowchart TD
  A[运行巡检] --> B{9 规则检查}
  B --> C[missing / collect_failed / stuck]
  B --> D[duplicate / analysis_missing / analysis_failed]
  B --> E[evidence_mismatch / snapshot_mismatch / overdue]
  C --> F[retry_collect 补采]
  D --> G[reparse 重解析]
  E --> H[mark_invalid / resync_snapshot]
  F --> I[incident resolved + audit 前后状态]
  G --> I
  H --> I
```

## 运行

```bash
# 后端
cd backend && pip install -r requirements.txt && uvicorn app.main:app --port 8000
# 前端（新终端）
cd frontend && npm install && npm run dev   # http://localhost:5173
# 测试
cd backend && python -m pytest tests -q
```

环境变量：`DATABASE_URL`（默认 SQLite）、`LLM_API_KEY`/`LLM_BASE_URL`/`LLM_MODEL`（Live，无密钥自动 Mock 并标识）。

## 演示路径（验收清单）

- [ ] 加载测试数据 → 总览 144 / 有效完成 133 / 完成率 92.36% / 提及率 74.44%（99/133）
- [ ] 按平台筛选，提及率分子分母可复算
- [ ] 任务详情：原文证据高亮、引用、attempt 历史
- [ ] 重新解析：状态变化、历次解析留痕、Mock 标识
- [ ] 运行巡检：9 类异常识别
- [ ] 修复一条异常：before/after、指标变化、刷新持久化

## 文档

| 文档 | 内容 |
|---|---|
| [docs/design-2026-12-24.md](docs/design-2026-12-24.md) | 详细设计：口径/模型/状态机/API/巡检/幂等 |
| [docs/borrowing-decisions.md](docs/borrowing-decisions.md) | GitHub 借用决策（许可证/活跃/取舍） |
| [openspec/](openspec/) | OpenSpec 规格（5 能力，validate --strict 通过） |

## AI 工具使用说明

开发使用 AI 编程工具生成初版代码与文档；人工检查环节：口径冻结、状态机与校验链设计评审、21 个关键路径测试、本地冒烟（导入→总览→巡检）、前端构建验证。未提交密钥与真实客户数据；平台名为维度标签，数据源为离线回放模拟，不爬取第三方 AI 平台。

## 未完成/边界

Live 解析需自备密钥（无密钥 503 不冒充）；PostgreSQL 切换路径已备未实测真实实例；演示视频与提交邮件不在本仓库范围。
