# 证据分析

## ADDED Requirements

### Requirement: 证据分析
系统 SHALL 对原始回答重解析并校验 evidence 为原文子串、citation 不越界，失败保留错误不编造。

#### Scenario: 证据校验失败
- WHEN evidence 非原文子串 THEN validation_status=failed
