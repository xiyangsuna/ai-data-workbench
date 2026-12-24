# 数据导入

## ADDED Requirements

### Requirement: 数据导入
系统 SHALL 一键导入 seed 并持久化 144 个逻辑任务，重复导入幂等不重复落库。

#### Scenario: 重复导入
- WHEN 同一 seed 导入两次 THEN task 数仍为 144
