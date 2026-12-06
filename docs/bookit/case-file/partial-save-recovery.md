# "Save review": how a partial save recovers (revision 4)

One button saves two separate records, always in this order:

1. **The outcome**, on the appointment list. This uses the existing close-ticket path, and the same write drives the no-show path.
2. **The review**, its own record, sent with a submit key.

The order lives in `frontend/src/pages/restlandBookit/saveFlow.js`. The screen no longer contains it.

| Case | What happens | Proof |
|---|---|---|
| The outcome save fails | The review is **not** sent. The message says "Outcome not saved: … The review was not submitted. Your entries are still here; saving again is safe." Every field keeps its value. | `saveFlow.test.mjs`: "outcome fails" |
| The outcome saves, the review fails | Two separate lines: "Outcome saved (Showed)." and the review's own error. The review stays a draft with what was typed. | `saveFlow.test.mjs`: "outcome saves, review fails"; `test_bookit_save_recovery.py::test_outcome_saved_then_review_fails_then_retry_submits_once` |
| Retry after a partial save | The outcome is no longer marked unsaved, so it is not written again. Only the review is sent. | `saveFlow.test.mjs`: "retry … only does the unfinished part" |
| The server saved the outcome, but the browser timed out and Save is pressed again | `close_ticket` writes no audit row when nothing changed. `sheet_edit` adds nothing when the same value is already waiting or stored. Result: 0 new edits and 0 new audit rows, so the no-show path is not started twice. | `test_a_retried_outcome_save_adds_no_second_edit_or_audit` |
| The server saved the review, but the response was lost and Save is pressed again | The same submit key returns the first result (`already: true`). There is still only 1 submitted record and 1 "submitted" audit row, and no second follow-up is scheduled. | `test_outcome_saved_then_review_fails_then_retry_submits_once`, `test_a_retried_review_with_a_follow_up_date_does_not_make_a_second_follow_up` |
| The browser reloads before the retry | The submit key is kept in `sessionStorage` (`bk_submit_<kind>_<target>`), so after a reload in the same tab the same key is sent again. A new key is made only after a successful submit. | Code in `useInteraction`; covered on the server by the same-key tests above |
| Save draft | Starts no message, follow-up or official action. The record stays "not submitted". | `test_save_draft_starts_nothing` |

## Limits (stated plainly)

- After a reload, typed text that was never saved as a draft is gone. Only saved drafts come back.
- `sessionStorage` is per tab. A retry from a **different** tab after a reload gets a new key. On the server, the outcome stays protected by "no change, no new write". The review would then be a second submission, which shows up as a correction in the timeline.
- There are no messages-provider or calendar calls on the review path to repeat. System messages are only handed to the follow-up sweep, once per submit.
- The browser tests use Node's built-in runner (`node --test`), because the frontend has no test runner.
