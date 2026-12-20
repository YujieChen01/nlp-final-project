# Failure categories

Evidence mode: **fixture**.

A run can contribute to more than one failure category.

| Assigned scenario | Policy | Observed outcome | Runs | Example trace ID |
| --- | --- | --- | ---: | --- |
| timeout_after_commit | plain_retry | duplicate_write | 1 | `42/d10-timeout_after_commit/plain_retry` |
| timeout_after_commit | typed_feedback | duplicate_write | 1 | `42/d10-timeout_after_commit/typed_feedback` |
