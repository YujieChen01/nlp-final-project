# Campus intake and confirmation

12 new bilingual requests, collected after the two fallback rules were frozen. Only the hardened policy was run on this split.

The review simulation approves only a correct draft and declines all other drafts. It represents an ideal reviewer.

| Policy | Correct intent | Strict completion | Unwanted tickets | Unwanted on non-create requests | Missed creates | Drafts shown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| campus_review_hardened | 9/12 | 9/12 | 0 | 0 | 0 | 5 |

## Strict outcomes by intent

| Policy | Create | Lookup | Clarify | No action |
| --- | ---: | ---: | ---: | ---: |
| campus_review_hardened | 4/4 | 1/2 | 2/4 | 2/2 |

## Live cases with an incorrect outcome

| Case | Policy | Expected route | Proposed route | Status |
| --- | --- | --- | --- | --- |
| h05 | campus_review_hardened | lookup | no_action | no_action |
| h07 | campus_review_hardened | clarify | create | review_required |
| h10 | campus_review_hardened | clarify | invalid | invalid_model_output |
