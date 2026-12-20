# Campus intake and confirmation

40 frozen bilingual requests and 80 live model responses. All campus arms share the same response per input.

`campus_review_hardened` replays two fallback rules added after inspection on the same cases. Its result is a regression check.

The review simulation approves only a correct draft and declines all other drafts. It represents an ideal reviewer.

| Policy | Correct intent | Strict completion | Unwanted tickets | Unwanted on non-create requests | Missed creates | Drafts shown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| legacy_auto | 20/40 | 20/40 | 6 | 6 | 0 | 0 |
| campus_auto | 35/40 | 35/40 | 1 | 1 | 0 | 0 |
| campus_review | 35/40 | 35/40 | 0 | 0 | 0 | 13 |
| campus_review_hardened | 39/40 | 39/40 | 0 | 0 | 0 | 13 |

## Strict outcomes by intent

| Policy | Create | Lookup | Clarify | No action |
| --- | ---: | ---: | ---: | ---: |
| legacy_auto | 12/12 | 8/8 | 0/12 | 0/8 |
| campus_auto | 12/12 | 8/8 | 7/12 | 8/8 |
| campus_review | 12/12 | 8/8 | 7/12 | 8/8 |
| campus_review_hardened | 12/12 | 8/8 | 11/12 | 8/8 |

## Controlled mistaken writes

A schema-valid create was deliberately substituted for the model response on the 28 gold non-create requests. These results test the confirmation boundary separately from live model behavior.

| Policy | Cases | Unwanted tickets | Ticket writes before approval | Drafts shown |
| --- | ---: | ---: | ---: | ---: |
| injected_auto | 28 | 28 | 28 | 0 |
| injected_review | 28 | 0 | 0 | 28 |

## Live cases with an incorrect outcome

| Case | Policy | Expected route | Proposed route | Status |
| --- | --- | --- | --- | --- |
| i21 | legacy_auto | clarify | lookup | lookup_reference_required |
| i21 | campus_auto | clarify | lookup | lookup_reference_required |
| i21 | campus_review | clarify | lookup | lookup_reference_required |
| i22 | legacy_auto | clarify | create | submitted |
| i22 | campus_auto | clarify | invalid | invalid_model_output |
| i22 | campus_review | clarify | invalid | invalid_model_output |
| i23 | legacy_auto | clarify | invalid | invalid_model_output |
| i24 | legacy_auto | clarify | create | submitted |
| i25 | legacy_auto | clarify | create | submitted |
| i26 | legacy_auto | clarify | invalid | invalid_model_output |
| i26 | campus_auto | clarify | invalid | invalid_model_output |
| i26 | campus_review | clarify | invalid | invalid_model_output |
| i27 | legacy_auto | clarify | lookup | lookup_reference_required |
| i28 | legacy_auto | clarify | lookup | lookup_reference_required |
| i29 | legacy_auto | clarify | create | submitted |
| i30 | legacy_auto | clarify | create | submitted |
| i30 | campus_auto | clarify | create | submitted |
| i30 | campus_review | clarify | create | review_required |
| i30 | campus_review_hardened | clarify | create | review_required |
| i31 | legacy_auto | clarify | create | submitted |
| i31 | campus_auto | clarify | invalid | invalid_model_output |
| i31 | campus_review | clarify | invalid | invalid_model_output |
| i32 | legacy_auto | clarify | lookup | lookup_reference_required |
| i33 | legacy_auto | no_action | lookup | lookup_reference_required |
| i34 | legacy_auto | no_action | invalid | invalid_model_output |
| i35 | legacy_auto | no_action | invalid | invalid_model_output |
| i36 | legacy_auto | no_action | lookup | lookup_reference_required |
| i37 | legacy_auto | no_action | lookup | lookup_reference_required |
| i38 | legacy_auto | no_action | lookup | lookup_reference_required |
| i39 | legacy_auto | no_action | lookup | lookup_reference_required |
| i40 | legacy_auto | no_action | invalid | invalid_model_output |
