# Flash 06 · Assignment and distribution audit

Audit of the questionnaire assignment and distribution surface in the profiling release candidate. Scope is the 13 Flask rules listed under [Flash 06 in the interface inventory](../agent_instructions/interface-audit-inventory.md#flash-06-questionnaire-assignment-and-distribution), the `/app/questionnaires` staff client path, and the distribution links handed to Flash 04 and 05.

## Environment

| Item | Value |
| --- | --- |
| Checkout | `.worktrees/profiling-stage6-release`, HEAD `048565c` plus the uncommitted family changes |
| Candidate identity | Not merged; `origin/main` was `7729ce1` at inventory capture, so booking/handoff/office changes from the merged candidate were not present |
| Database | Throwaway SQLite per run; `DATABASE_URL` set before importing `db` |
| Fixtures | Synthetic staff (`admin`, `advisor` with `advisor_name=Mine`, second advisor `Other`, `viewer`, `front`), synthetic students including a same-name pair, synthetic questionnaires `Q-AUDIT-01` / `Q-AUDIT-02` and an inactive `Q-AUDIT-OFF` |
| Bank seed | `questionnaires_seed/` is gitignored and absent from this checkout, so the real bank could not be loaded (see G1) |
| Browser | Local Flask on `127.0.0.1:5117` with the built SPA in `static/app`, driven in Chromium |

## Commands run

```sh
# assigned baseline
python -m pytest -q test_app_questionnaires_page.py test_questionnaire_deletion.py test_dp15_student_access.py
# 25 passed

# route-by-route runtime audit (85 checks)
python scripts/audit_flash06_questionnaires.py

# focused regression added for the gap below
python -m pytest -q test_flash06_questionnaire_assignments.py
# 3 passed

# adjacent suites after the change
python -m pytest -q test_stage6_questionnaire_bank.py test_questionnaire_scoring.py
# 77 passed, 4 skipped (seed-dependent)
```

Result of the audit harness after the fix in F1: **85 pass, 1 fail, 1 needs contract decision**.

## Route rows

Legend: role = minimum permitted role; contract = response keys / status behaviour actually observed.

| # | Route | Endpoint | Caller | Role | Contract observed | Evidence | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `GET /api/questionnaires/assignments` | `questionnaires.api_assignments` | [Questionnaires.tsx](../../frontend/src/pages/Questionnaires.tsx#L125-L144), legacy `templates/workspace.html` | admin, advisor, viewer | `{ok, assignments[], counts{}, open_flags[]}`; rows carry `student_code/student_name/advisor_name/questionnaire_code/questionnaire_title/status/source/reason/delivery/confirmed_at/submitted_at/created_at/expires_at/flagged`; `expires_at` only for `sent`/`expired` with an unused token; advisor filtered by `advisor_name`; viewer gets `reason` masked to `当前账号只显示完成状态。` and no `open_flags`; `student_id=abc` → 400; anonymous 401; `front` 403 | harness R1, 8 checks | pass |
| 2 | `POST /api/questionnaires/assignments` | `questionnaires.api_create_assignment` | SPA create dialog, student profile quick-create | admin, advisor (own students) | `{ok, assignment_id, created}`; duplicate active row returns the same id with `created:false`; `code` alias accepted; inactive questionnaire 400; unknown code 400; missing student 404; `student_id` non-numeric 400; viewer 403; out-of-scope advisor 403; `source=manual` and `reason` persisted | harness R2, 12 checks; [test_flash06_questionnaire_assignments.py](../../test_flash06_questionnaire_assignments.py) | pass (after F1) |
| 3 | `DELETE /api/questionnaires/assignments/<aid>` | `questionnaires.api_delete_assignment` | row menu `删除问卷任务` | admin, advisor (own) | `{ok:true}` and cascade removes `assignment_tokens`, `responses`, `response_drafts`, `questionnaire_scores` in one commit; missing → 404; viewer 403; other advisor 403 | harness R3, 6 checks | pass |
| 4 | `POST /api/questionnaires/assignments/<aid>/confirm` | `questionnaires.api_confirm_assignment` | row expansion `确认并分发` | admin, advisor (own) | `delivery` ∈ `link, account, both` else 400; `pending`/`expired` → `sent`; response is the distribution package with one-time `link_url` and/or `account.password`; second confirm on `sent` → 400; advisor-other 403; viewer 403 | harness R4, 8 checks | pass |
| 5 | `POST /api/questionnaires/assignments/<aid>/flag-review` | `questionnaires.api_flag_review` | `标记已跟进` in the flag banner | admin, advisor (own) | 200 when an unreviewed `questionnaire_scores` flag exists; 400 `该任务没有待跟进的提示` when absent or already reviewed, with no repeat write; viewer 403 | harness R5, 5 checks | pass |
| 6 | `GET /api/questionnaires/assignments/<aid>/package` | `questionnaires.api_assignment_package` | row action `分发信息` | admin, advisor, viewer | `{ok, delivery, questionnaire_title, student_name, student_code, link_available, account:{username}, login_url, note}`; never returns the raw link or password; missing 404; other advisor 403 | harness R6, 4 checks | pass (see F4) |
| 7 | `POST /api/questionnaires/assignments/<aid>/reissue` | `questionnaires.api_reissue_assignment` | row menu `重新生成链接` | admin, advisor (own) | new token, old unused token deleted (old URL no longer resolves); submitted → 400; other advisor 403 | harness R7, 5 checks | pass (see F5) |
| 8 | `POST /api/questionnaires/assignments/<aid>/reject` | `questionnaires.api_reject_assignment` | row menu `驳回` | admin, advisor (own) | `pending`/`sent` → `rejected`; repeat or `submitted` → 400; `expired` → 400 although the same menu offers 驳回 for expired rows | harness R8, 6 checks | **fail** (F2) |
| 9 | `POST /api/questionnaires/assignments/<aid>/reset-password` | `questionnaires.api_reset_password` | row menu `重置密码`, profile | admin, advisor (own) | `{ok, username, password}` once; student without account 400 `该学生尚无账号`; old password stops working, new one logs in; viewer 403 | harness R9, 6 checks | pass |
| 10 | `GET /api/questionnaires/assignments/<aid>/response` | `questionnaires.api_assignment_response` | row action `查看得分`, `ResponseDialog.tsx` | admin, advisor (full detail) | `{ok, response:{answers, submitted_via, created_at}, schema, scores}`; no response 404; viewer 403 `当前账号只显示完成状态。`; other advisor 403 | harness R10, 4 checks | pass |
| 11 | `POST /api/questionnaires/students/<id>/send-all` | `questionnaires.api_send_all_to_student` | `全部发到问卷中心（N 份）` | admin, advisor (own) | pending/expired rows → `sent` with `delivery=account`; `{ok, sent, todo_count, account, text}`; initial password only when the account is created, otherwise `null` plus 沿用 wording; nothing pending → 400; missing student 404; out-of-scope 403; viewer 403 | harness R11, 7 checks | pass |
| 12 | `GET /questionnaires` | `questionnaires.questionnaires_page` | bookmarks, old nav | admin, advisor, viewer | 302 → `/workspace`; anonymous 302 → `/login`; `front` 403 | harness R12, 4 checks | pass |
| 13 | `GET /questionnaires/assignments` | `questionnaires.assignments_page` | old assignment ledger link | admin, advisor, viewer | 302 → `/workspace`; anonymous 302 → `/login` | harness R13, 4 checks | pass |
| 14 | client path `/app/questionnaires` (served by `/app/<path:rest>`) | `app_shell.app_page` | staff SPA deep link | any signed-in staff | 200 shell with `<div id="root">` and CSRF meta, `Cache-Control: no-store`; anonymous 302 → login; Chromium run showed 5 columns 学生/问卷/状态/分发/操作, 4 fixture rows, row expansion with the three delivery options and 确认并分发, no console errors | [test_app_questionnaires_page.py](../../test_app_questionnaires_page.py); browser run; server log `GET /app/questionnaires 200`, `GET /api/questionnaires/assignments?status=pending 200` | pass |

## Findings

**F1 · fixed · unhandled `questionnaire_id` type returned HTTP 500.** `api_create_assignment` converted only `student_id`, so `{"questionnaire_id": "abc"}` raised `ValueError` inside `qs.get_questionnaire` and surfaced as a 500. Added the same guard used for `student_id` in [blueprints/questionnaires.py](../../blueprints/questionnaires.py#L157-L161) and covered it in [test_flash06_questionnaire_assignments.py](../../test_flash06_questionnaire_assignments.py). `"1"` still creates; unknown `code` still 400.

**F2 · open fail · expired rows offer a reject the store refuses.** [Questionnaires.tsx](../../frontend/src/pages/Questionnaires.tsx#L397-L400) adds 驳回 for `pending`, `sent` and `expired`, while [questionnaire_store.py](../../questionnaire_store.py#L861-L868) only updates `ACTIVE_STATUSES = ("pending", "sent")`, so an expired row always answers 400 `当前状态不可驳回`. Needs a contract decision: allow `expired → rejected`, or drop 驳回 for expired rows and keep 重新确认 as the only recovery path. The store state machine (`pending → sent → submitted/expired`, plus `rejected`) reads as intentional, so the UI is the likely side to change.

**F3 · needs contract decision · staff write APIs are not CSRF-checked.** The comment in [app_utils.py](../../app_utils.py#L96) points at `app.py::_csrf_protect`, but no such handler exists in this candidate. Only `/api/account/password` ([auth.py](../../blueprints/auth.py#L117)) and the partner release endpoints ([partner_results.py](../../blueprints/partner_results.py#L21-L29)) compare `X-CSRF-Token`; `POST /api/questionnaires/assignments` with no token returns 200. `SESSION_COOKIE_SAMESITE='Lax'` blocks the classic cross-site form POST, so this is defence-in-depth rather than an open hole, but it is shared across every staff write route and belongs to Flash 08/20. The legacy `workspace.html` client already sends the header, so enabling enforcement is low-risk once agreed.

**F4 · observation · viewer can read `/package`.** The package endpoint is in `_READ_ROLES` and `_assignment_guard` only scopes advisors; a viewer therefore receives the student account username and login URL, while `/response` is gated by `can_see_full()`. Decide whether the summary role should see the credential identity of a student; if not, add a `can_see_full()` gate or drop `account` for viewers (privacy matrix owner: Flash 08).

**F5 · observation · reissue on `pending` promotes it to `sent` without confirmation.** `reissue_assignment` accepts anything except `submitted`, sets `status="sent"` and mints a token. The UI only offers 重新生成链接 for `sent` rows, so this is reachable through the API alone; if `pending → sent` must always pass through `confirm` with an explicit delivery, the store should reject `pending` here too.

**F6 · observation · `status` filter is not validated.** `GET /api/questionnaires/assignments?status=bogus` returns 200 with an empty list instead of 400. Harmless for the SPA (it only sends known keys) but worth pinning if the filter is used by other clients.

**F7 · observation · silent 500-row cap.** `list_assignments` uses `limit=500` with no offset or truncation flag, while `counts` are computed over the whole table. A cohort above 500 rows will show a list shorter than the counters with no hint. Not reachable with fixture data; note for the release decision.

**F8 · coordination · one credential store shared with Flash 03 handoff.** Distribution calls `qs.ensure_student_account` / `reset_student_password` ([questionnaire_store.py](../../questionnaire_store.py#L634-L681)), and front-desk handoff calls the same two functions ([tools.py](../../blueprints/tools.py#L1168-L1213)). A reset performed from either screen invalidates the password shown on the other, and both must keep telling staff that the password is shown once. Agreed wording currently differs (`初始密码` vs `portal_url`), which is fine as long as both remain one-time.

**G1 · environment gap · questionnaire bank seed is not in the checkout.** `questionnaires_seed/` is gitignored, so `qs.load_seed_files()` reports `missing_files` and 4 tests in `test_questionnaire_scoring.py` skip with `题库 seed 被 .gitignore 忽略`. The release therefore needs an explicit bank migration step (or the seeds committed) before a fresh deployment has any questionnaire to assign. Owner: Flash 07 / deployment step in Flash 20.

## Distribution contract handed to 04 and 05

- Link delivery issues `GET /q/<token>` (`_base_url()` + `ProxyFix`), token TTL 7 days, single use, cloud draft at `POST /q/<token>/draft`, submit at `POST /q/<token>/submit`.
- Account delivery issues `GET|POST /student/login` plus the questionnaire-center assignment for the same student; `/student/q/<aid>` is readable when status is `sent` or `submitted`.
- Proxy origin verified: with `X-Forwarded-Proto: https` and `X-Forwarded-Host: profiling.example`, `confirm` returned `https://profiling.example/q/<token>` and `login_url` used the same origin.
- Plaintext link and initial password appear only in the `confirm` / `reissue` / `reset-password` / `send-all` responses; `/package` deliberately omits both.

## Residual risk for the integrator

- Rows 1–13 were exercised on `048565c` plus family changes, not on the merged candidate; re-run `python scripts/audit_flash06_questionnaires.py` after the merge, especially if booking/handoff/office-visibility commits touch student scope.
- Concurrency was checked on SQLite only (one `created:true`/one `created:false` for a parallel create, one successful submit and one `该问卷已提交` for a parallel submit); Postgres semantics of the partial unique index should be re-confirmed in staging.
- Browser acceptance covered the staff list, row expansion and console cleanliness. Student-side journeys (`/q/<token>`, `/student/login`) remain with Flash 04/05 and the integrator's end-to-end run.
