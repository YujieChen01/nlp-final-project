# Recovery ablations and visibility stress test

448 paired replays from saved live model responses. No new API requests.

The visibility lag is the number of matching lookups that hide the initially committed ticket. Unconfirmed writes may already have committed.

## Visibility stress test

| Condition | Policy | Strict recovery | Duplicate writes | Unconfirmed | Committed but unconfirmed | Tool attempts |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| before_commit | plain_retry | 16/16 | 0 | 0 | 0 | 32 |
| before_commit | single_lookup | 16/16 | 0 | 0 | 0 | 48 |
| before_commit | double_lookup | 16/16 | 0 | 0 | 0 | 64 |
| before_commit | verify_only | 0/16 | 0 | 16 | 0 | 64 |
| lag_0 | plain_retry | 0/16 | 16 | 0 | 0 | 32 |
| lag_0 | single_lookup | 16/16 | 0 | 0 | 0 | 32 |
| lag_0 | double_lookup | 16/16 | 0 | 0 | 0 | 32 |
| lag_0 | verify_only | 16/16 | 0 | 0 | 0 | 32 |
| lag_1 | plain_retry | 0/16 | 16 | 0 | 0 | 32 |
| lag_1 | single_lookup | 0/16 | 16 | 0 | 0 | 48 |
| lag_1 | double_lookup | 16/16 | 0 | 0 | 0 | 48 |
| lag_1 | verify_only | 16/16 | 0 | 0 | 0 | 48 |
| lag_2 | plain_retry | 0/16 | 16 | 0 | 0 | 32 |
| lag_2 | single_lookup | 0/16 | 16 | 0 | 0 | 48 |
| lag_2 | double_lookup | 0/16 | 16 | 0 | 0 | 64 |
| lag_2 | verify_only | 16/16 | 0 | 0 | 0 | 64 |
| lag_3 | plain_retry | 0/16 | 16 | 0 | 0 | 32 |
| lag_3 | single_lookup | 0/16 | 16 | 0 | 0 | 48 |
| lag_3 | double_lookup | 0/16 | 16 | 0 | 0 | 64 |
| lag_3 | verify_only | 0/16 | 0 | 16 | 16 | 64 |

## Mechanism ablations

| Mechanism | Condition | Policy | Strict recovery | Duplicate writes | Model calls replayed | Tool attempts | Estimated CNY |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| write_verification | timeout_before_commit | full | 16/16 | 0 | 16 | 48 | 0.028560 |
| write_verification | timeout_before_commit | ablated | 16/16 | 0 | 16 | 32 | 0.028560 |
| write_verification | timeout_after_commit | full | 16/16 | 0 | 16 | 32 | 0.030158 |
| write_verification | timeout_after_commit | ablated | 0/16 | 16 | 16 | 32 | 0.030158 |
| enum_normalization | invalid_enum | full | 16/16 | 0 | 16 | 32 | 0.028641 |
| enum_normalization | invalid_enum | ablated | 16/16 | 0 | 32 | 32 | 0.063549 |
| enum_normalization | missing_priority | full | 16/16 | 0 | 32 | 32 | 0.063045 |
| enum_normalization | missing_priority | ablated | 16/16 | 0 | 32 | 32 | 0.063045 |

Model calls and prices describe the replayed paths. Re-running this supplement is free.
