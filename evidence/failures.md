# Failure categories

Evidence mode: **live**.

A run can contribute to more than one failure category.

| Assigned scenario | Policy | Observed outcome | Runs | Example trace ID |
| --- | --- | --- | ---: | --- |
| invalid_enum | plain_retry | tool_budget_exhausted | 16 | `42/c23-invalid_enum/plain_retry` |
| missing_priority | plain_retry | tool_budget_exhausted | 16 | `42/c27-missing_priority/plain_retry` |
| persistent_rate_limit | bounded_repair | tool_budget_exhausted | 16 | `42/c27-persistent_rate_limit/bounded_repair` |
| persistent_rate_limit | plain_retry | tool_budget_exhausted | 16 | `42/c26-persistent_rate_limit/plain_retry` |
| persistent_rate_limit | typed_feedback | model_budget_exhausted | 16 | `42/c21-persistent_rate_limit/typed_feedback` |
| timeout_after_commit | plain_retry | duplicate_write | 16 | `42/c26-timeout_after_commit/plain_retry` |
| timeout_before_commit | typed_feedback | unconfirmed_write | 16 | `42/c27-timeout_before_commit/typed_feedback` |
