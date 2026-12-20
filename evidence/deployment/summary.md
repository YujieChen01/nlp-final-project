# Campus helpdesk prototype experiment

512 SQLite-backed paired replays from saved live model proposals. No new API calls.

Each condition crosses the storage guarantee with the timeout response. Strict success requires one correct ticket returned and no extra writes.

| Condition | Backend and policy | Strict passes | Duplicate writes | Tool attempts |
| --- | --- | ---: | ---: | ---: |
| clean | Ordinary + lookup | 16/16 | 0 | 16 |
| clean | Ordinary + retry | 16/16 | 0 | 16 |
| clean | Idempotent + lookup | 16/16 | 0 | 16 |
| clean | Idempotent + retry | 16/16 | 0 | 16 |
| before_commit | Ordinary + lookup | 16/16 | 0 | 48 |
| before_commit | Ordinary + retry | 16/16 | 0 | 32 |
| before_commit | Idempotent + lookup | 16/16 | 0 | 48 |
| before_commit | Idempotent + retry | 16/16 | 0 | 32 |
| after_commit | Ordinary + lookup | 16/16 | 0 | 32 |
| after_commit | Ordinary + retry | 0/16 | 16 | 32 |
| after_commit | Idempotent + lookup | 16/16 | 0 | 32 |
| after_commit | Idempotent + retry | 16/16 | 0 | 32 |
| one_stale_lookup | Ordinary + lookup | 0/16 | 16 | 48 |
| one_stale_lookup | Ordinary + retry | 0/16 | 16 | 32 |
| one_stale_lookup | Idempotent + lookup | 16/16 | 0 | 48 |
| one_stale_lookup | Idempotent + retry | 16/16 | 0 | 32 |
| three_stale_lookups | Ordinary + lookup | 0/16 | 16 | 48 |
| three_stale_lookups | Ordinary + retry | 0/16 | 16 | 32 |
| three_stale_lookups | Idempotent + lookup | 16/16 | 0 | 48 |
| three_stale_lookups | Idempotent + retry | 16/16 | 0 | 32 |
| invalid_then_timeout | Ordinary + lookup | 0/16 | 16 | 64 |
| invalid_then_timeout | Ordinary + retry | 0/16 | 16 | 48 |
| invalid_then_timeout | Idempotent + lookup | 16/16 | 0 | 64 |
| invalid_then_timeout | Idempotent + retry | 16/16 | 0 | 48 |
| limited_then_timeout | Ordinary + lookup | 0/16 | 16 | 64 |
| limited_then_timeout | Ordinary + retry | 0/16 | 16 | 48 |
| limited_then_timeout | Idempotent + lookup | 16/16 | 0 | 64 |
| limited_then_timeout | Idempotent + retry | 16/16 | 0 | 48 |
| persistent_rate_limit | Ordinary + lookup | 0/16 | 0 | 64 |
| persistent_rate_limit | Ordinary + retry | 0/16 | 0 | 64 |
| persistent_rate_limit | Idempotent + lookup | 0/16 | 0 | 64 |
| persistent_rate_limit | Idempotent + retry | 0/16 | 0 | 64 |

## Across all conditions

| Backend and policy | Strict passes | Duplicate writes | Other unwanted writes | Mean tool attempts |
| --- | ---: | ---: | ---: | ---: |
| Ordinary + lookup | 48/128 | 64 | 0 | 3.00 |
| Ordinary + retry | 32/128 | 80 | 0 | 2.38 |
| Idempotent + lookup | 112/128 | 0 | 0 | 3.00 |
| Idempotent + retry | 112/128 | 0 | 0 | 2.38 |
