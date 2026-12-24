# 任务状态

## ADDED Requirements

### Requirement: 任务状态
系统 SHALL 以 execution/analysis/health 三维分离管理状态，非法迁移返回 409。

#### Scenario: 非法迁移
- WHEN 请求非法状态迁移 THEN 返回 409 且状态不变
