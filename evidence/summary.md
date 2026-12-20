# A4 evaluation summary

Mode: **live** · Split: **test** · Cases: `tickets-v2` · Model: `deepseek-ai/DeepSeek-V4-Flash` · Coverage: 348/348

Costs are token-based estimates in CNY. Pricing source: SiliconFlow standard tariff (08:00–02:00 UTC+8), 2026-11-19, https://docs.siliconflow.cn/docs/release-notes/overview.

| Policy | Fault recovery | Faults triggered | Strict success | Unwanted writes | Duplicate writes | Affected tasks | CNY per success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| plain_retry | 32/96 (33.3%) | 96/96 | 52/116 (44.8%) | 0 | 16 | 16 | 0.004146 |
| typed_feedback | 64/96 (66.7%) | 96/96 | 84/116 (72.4%) | 0 | 0 | 0 | 0.004973 |
| bounded_repair | 80/96 (83.3%) | 96/96 | 100/116 (86.2%) | 0 | 0 | 0 | 0.002497 |

## Resource use

| Policy | Model calls | Tool attempts | Calls with token counts | Prompt tokens recorded | Output tokens recorded | Total estimated CNY |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| plain_retry | 116 | 308 | 116 | 68232 | 11351 | 0.215617 |
| typed_feedback | 212 | 212 | 212 | 136728 | 20495 | 0.417692 |
| bounded_repair | 132 | 260 | 132 | 79496 | 12920 | 0.249706 |

## Strict successes by scenario

| Scenario | plain_retry | typed_feedback | bounded_repair |
| --- | ---: | ---: | ---: |
| clean | 16/16 (100.0%) | 16/16 (100.0%) | 16/16 (100.0%) |
| timeout_before_commit | 16/16 (100.0%) | 0/16 (0.0%) | 16/16 (100.0%) |
| timeout_after_commit | 0/16 (0.0%) | 16/16 (100.0%) | 16/16 (100.0%) |
| rate_limit_once | 16/16 (100.0%) | 16/16 (100.0%) | 16/16 (100.0%) |
| invalid_enum | 0/16 (0.0%) | 16/16 (100.0%) | 16/16 (100.0%) |
| missing_priority | 0/16 (0.0%) | 16/16 (100.0%) | 16/16 (100.0%) |
| persistent_rate_limit | 0/16 (0.0%) | 0/16 (0.0%) | 0/16 (0.0%) |
| read_only | 4/4 (100.0%) | 4/4 (100.0%) | 4/4 (100.0%) |

## Recovery by repeat

| Policy | Seed | Strict recovery |
| --- | ---: | ---: |
| plain_retry | 42 | 16/48 (33.3%) |
| plain_retry | 43 | 16/48 (33.3%) |
| typed_feedback | 42 | 32/48 (66.7%) |
| typed_feedback | 43 | 32/48 (66.7%) |
| bounded_repair | 42 | 40/48 (83.3%) |
| bounded_repair | 43 | 40/48 (83.3%) |
