# AI 数据工作台团队版

## Why
将笔试演示型 MVP 改为真实数据、可恢复、适合小团队自建部署的工作台；不再提供 Mock/seed/离线生成业务结果。

## What Changes
- 官方 OpenAI/Gemini/Perplexity API 采集和真实 CSV/JSON 原文导入，来源可辨认，未配置不降级造数据。
- 业务资产/问题与每日监测计划，真实模型分析和严格证据验证。
- PostgreSQL/Alembic、独立持久化 Worker、租约/限额/去重和执行记录。
- 团队登录/角色/CSRF/登录限速、实际用户审计、真实指标 SQL 聚合与导出。
- URL 工作台页面、配置/导入/计划/执行/审计入口，移除测试数据与模式选择。
- 本地容器部署形态、备份到新库恢复脚本、同步开发文档与 AGENTS.md。

## Impact
修改现有 backend/frontend，不引入多租户、网页端自动采集或多 Agent 框架。保留数据库历史，将 legacy 与真实来源隔离，不擅自清库。真实外部调用与 PostgreSQL/容器验收需要密钥、费用授权和 Docker 引擎，不把自动化替身当成外部实测。
