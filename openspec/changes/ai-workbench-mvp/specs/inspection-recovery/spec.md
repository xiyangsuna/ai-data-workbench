# 真实巡检恢复

## ADDED Requirements

### Requirement: 实际时钟巡检
系统 SHALL 使用实际 UTC 时间和业务截止时间检查缺失、失败、卡住、重复、缺分析、分析失败、证据差错、computed 快照差错和逾期，不注入演示时钟或预埋异常。

#### Scenario: 尚未调度
- WHEN 任务的 scheduled_at 尚未到达
- THEN 不判漏采或逾期

### Requirement: 可追溯异步修复
系统 SHALL 将 retry_collect/reparse/mark_invalid/resync_snapshot 提交持久化执行，保留修复前后状态与实际登录用户，复核问题消失后才关闭异常。

#### Scenario: 修复失败
- WHEN 平台调用或证据核验失败
- THEN 原文/错误/执行记录保留，不谎称 resolved

#### Scenario: 标无效
- WHEN 用户确认 mark_invalid
- THEN 证据和应有任务分母保留，不再计有效完成或异常待办
