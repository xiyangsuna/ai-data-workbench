# AI 数据采集与分析工作台 MVP

## Why
笔试要求端到端跑通数据接入→任务状态→AI分析→结果展示→异常巡检/恢复，考状态正确、证据追溯、故障恢复。

## What Changes
- 数据导入：144 逻辑任务 seed 幂等导入持久化
- 任务状态：execution/analysis/health 三维状态机
- 证据分析：AI 重解析 Mock/Live 同校验，evidence 子串、citation 不越界
- 巡检恢复：9 规则巡检、四修复动作、审计留痕
- 工作台 UI：总览/列表/详情/异常中心，白底真实 API

## Impact
新建 ~/workspace/ai-workbench-exam 全栈，不改 CommercePilot。
