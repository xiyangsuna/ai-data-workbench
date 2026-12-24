# 巡检恢复

## ADDED Requirements

### Requirement: 巡检恢复
系统 SHALL 以 9 条确定性规则巡检并支持 retry_collect/reparse/mark_invalid/resync_snapshot 修复写审计。

#### Scenario: 修复闭环
- WHEN 异常修复成功 THEN incident resolved 且 audit 有前后状态
