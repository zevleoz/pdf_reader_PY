# Flash 07 · Questionnaire bank and scoring rules — interface audit

- Date: 2026-11-29
- Plan: [interface-audit-flash-plan.md](../agent_instructions/interface-audit-flash-plan.md) · Inventory: [interface-audit-inventory.md](../agent_instructions/interface-audit-inventory.md)
- Candidate audited: `profiling-stage6-release` @ `048565c` (the release checkout also carries uncommitted family edits; the only one in this work order's file is `student_form`'s `show_home`, which belongs to 04/05. This audit ran on a clean isolated checkout of `048565c`.)
- Isolated checkout: `.worktrees/flash-07-bank` on branch `audit/flash-07-bank`, fresh temp SQLite per run, no network provider calls.
- Staff SPA build audited: committed `static/app/assets/index-Bt6-yKpp.js` (build artifact last refreshed at `9796c49`, 2026-11-25). A rebuild is Flash 20's check.
- 10 rules · 10 application method bindings, all owned by this work order.

## Result summary

| # | Route | Methods | Result |
|---|---|---|---|
| 1 | `/api/questionnaires/bank` | GET, HEAD, OPTIONS | **pass** |
| 2 | `/api/questionnaires/bank/<int:qid>/toggle` | OPTIONS, POST | **fail → fixed (F1)** |
| 3 | `/api/questionnaires/rules` | GET, HEAD, OPTIONS | **pass** |
| 4 | `/api/questionnaires/rules` | OPTIONS, POST | **pass** (F5 observation) |
| 5 | `/api/questionnaires/rules/<int:vid>` | GET, HEAD, OPTIONS | **pass** (F4 observation) |
| 6 | `/api/questionnaires/rules/<int:vid>/delete` | OPTIONS, POST | **fail → fixed (F3)** |
| 7 | `/api/questionnaires/rules/<int:vid>/publish` | OPTIONS, POST | **pass** |
| 8 | `/api/questionnaires/rules/try` | OPTIONS, POST | **fail → fixed (F2)** |
| 9 | `/api/questionnaires/rules/validate` | OPTIONS, POST | **pass** |
| 10 | `/questionnaires/bank` | GET, HEAD, OPTIONS | **pass** (F6 needs contract decision) |

## Route rows

Callers: `/app/questionnaire-bank` = [QuestionnaireBank.tsx](../../frontend/src/pages/QuestionnaireBank.tsx) (staff SPA, `role === "admin" || role === "advisor"` gate); legacy page = [templates/questionnaires/bank.html](../../templates/questionnaires/bank.html) (Alpine, `data-role` from server session). Roles: `_READ_ROLES = admin, advisor, viewer`; `_ADMIN_ROLES = admin, advisor`; `front` is blocked for the whole namespace by the front-desk guard.

| # | Route | Caller | Expected role | Input → response contract | Verification | Result |
|---|---|---|---|---|---|---|
| 1 | `GET /api/questionnaires/bank` | SPA + legacy page, both with `?with_schema=1` | read roles; front 403; anonymous 401 | `{ok, questionnaires:[{id, code, title, description, is_active, created_at}]}`, `+schema` only for `with_schema` in `("1","true")`; rows ordered by id | `test_bank_list_returns_schema_for_page_roles`, `test_bank_list_api_still_allows_viewer_but_page_denies_client_side`, `test_old_bank_page_remains_admin_advisor_only`; live SPA shows 6 rows with 7/9/46/20/35/30 questions | pass |
| 2 | `POST /api/questionnaires/bank/<qid>/toggle` | SPA admin button, legacy admin button | admin only; advisor/viewer 403 | `{active: bool}` → `{ok, is_active: 0|1}`; unknown id 404 | `test_toggle_is_admin_only_and_confirms_server_state`, `test_toggle_missing_questionnaire_returns_404`, `test_toggle_requires_explicit_boolean_and_never_silently_disables`, `test_toggle_accepts_zero_and_explicit_false_string`; live UI stop/start of `Q-STRESS-01` persisted across reload | fail → fixed (F1) |
| 3 | `GET /api/questionnaires/rules` | no in-repo caller (see F6) | read roles | `{ok, versions:[…rules_json…]} newest first, published_id, known_codes}` | `test_rule_reads_allow_viewer_but_writes_are_admin_only`, `test_invalid_draft_cannot_publish_and_leaves_the_active_version`; empty DB returns `versions: []`, `published_id: null`, 136 known codes | pass |
| 4 | `POST /api/questionnaires/rules` | no in-repo caller | admin only | `{rules | rules_text, note}` → `{ok, version_id, errors}`; invalid rules still create a draft and return errors (documented non-blocking save) | `test_rules_save_returns_validation_errors_but_keeps_the_draft`, `test_rules_save…`; `{}` / non-object / `rules_text` parse failure → 400 | pass |
| 5 | `GET /api/questionnaires/rules/<vid>` | no in-repo caller | read roles | `{ok, version:{…, rules}}`; missing 404 | `test_rules_delete_contract` (post-delete 404); corrupt `rules_json` returns `200` with `rules: {}` | pass (F4) |
| 6 | `POST /api/questionnaires/rules/<vid>/delete` | no in-repo caller | admin only | draft only; published → 400 `仅可删除 draft 版本`; missing version → 404 | `test_rules_delete_contract` | fail → fixed (F3) |
| 7 | `POST /api/questionnaires/rules/<vid>/publish` | no in-repo caller | admin only | 400 `规则存在错误，无法发布` + `errors` when validation fails (warnings allowed); success archives the previous published row | `test_invalid_draft_cannot_publish_and_leaves_the_active_version`; sequential publishes keep exactly one `published`; re-publishing an archived version works | pass |
| 8 | `POST /api/questionnaires/rules/try` | no in-repo caller | admin + advisor (advisor scoped to own students) | `{student_id, rules|rules_text?}` → `{ok, hits[], items[], errors[], report_id}`; no report 404; foreign student 403 | `test_rules_trial_defaults_to_the_published_version`, `test_rules_trial_rejects_students_without_reports`, `test_rules_trial_respects_advisor_scope` | fail → fixed (F2) |
| 9 | `POST /api/questionnaires/rules/validate` | no in-repo caller | admin + advisor | `{rules|rules_text}` → `{ok, errors[]}`; unknown indicator code is a `警告 …` entry, not an error | `test_rules_save_returns_validation_errors_but_keeps_the_draft`, `test_rules_trial_defaults_to_the_published_version` | pass |
| 10 | `GET /questionnaires/bank` | legacy bank page (staff nav, `旧版题库` link from the SPA) | admin + advisor 200, viewer 403 HTML, anonymous 302 → `/login?next=…` | renders `questionnaires/bank.html` with the session role; no rules UI | `test_old_bank_page_remains_admin_advisor_only`; anonymous probe returns 302 | pass |

## Findings

### F1 · Malformed toggle request silently deactivated the questionnaire (fixed)

`api_bank_toggle` used `bool(data.get("active"))`. A body without `active`, a non-JSON body (`_json_body()` returns `{}`), or `{"active": "false"}` therefore resolved to `False`/`True` by truthiness: `{}`, `null`, form-encoded `active=0` and `active=yes` all **disabled the questionnaire**, and `"false"` **enabled** it. Because `api_create_assignment` (06) rejects inactive questionnaires, one malformed request suspended new assignments for that questionnaire until an admin noticed.

Fix: `_parse_active_flag` accepts `bool`, `0/1`, and `"true"/"false"/"1"/"0"`, and returns 400 `active 必须是布尔值` otherwise. Both in-repo callers already send JSON booleans.

### F2 · Rule trial could not use the published ruleset (fixed)

`api_rules_try` documented "缺省用当前 draft 或 published", but `_parse_rules_payload` rejects a missing `rules` before the `if rules is None` fallback could run. Omitting `rules` returned 400 `rules 必须是 JSON 对象`; the fallback was dead code. Evidence: `{"student_id": 1}` → 400 even with a published version.

Fix: an absent `rules`/`rules_text` now loads the published version and returns 404 `当前没有已发布的规则…` when none exists; explicit rules still win.

### F3 · Deleting a missing rule version reported a contract error (fixed)

`/delete` returned 400 `仅可删除 draft 版本` for a nonexistent id. Fix: 404 `版本不存在` first, then the draft-only guard.

### F4 · Corrupt stored rules are hidden on read (observation)

`GET /api/questionnaires/rules/<vid>` swallows a JSON decode error and returns `rules: {}` with 200, while `/publish` correctly refuses with 400 `规则 JSON 损坏，无法发布`. Read is only diagnostic here, so this is recorded rather than changed; a UI consumer added later would show an empty editor over a corrupt version.

### F5 · Rule version numbers can be reused (observation)

`save_rule_version` allocates `max(version)+1`, so deleting the newest draft frees its label and its row id (SQLite reuses the max rowid). Verified: after deleting version 3, the next save is again id 3 / version 3. No table references a rule version by id, so nothing points at a stale row; recorded so the integrator does not read version labels as globally unique.

### F6 · No in-repo caller for the seven rules endpoints (needs contract decision)

Neither bank surface exposes scoring rules: the SPA page only lists/toggles the bank, and the legacy page has the same two actions. `GET/POST /api/questionnaires/rules`, `/<vid>`, `/validate`, `/try`, `/publish`, `/delete` are therefore a headless admin API (curl/script only) in this candidate. Each behaves as documented above, but there is no acceptance path for "edit rules in the product". Decide before rollout whether the release ships the rules API without a screen, and note that the rules UI was never in scope of the stage-6 bank shell.

Related deployment dependency: `questionnaires_seed/*.json` and `_rules_v1.json` are `.gitignore`d and only imported by `scripts/migrate_2_0_questionnaires.py` (step 4 of [deployment_runbook.md](../deployment_runbook.md)). A candidate database without that step has an empty bank and no published rules; `load_rules_seed` only publishes when zero versions exist.

## Contract decisions and cross-work-order notes

- **CSRF**: no server-side `X-CSRF-Token` check exists for these writes (verified: toggle and rules save succeed without the header). The SPA and legacy page both send it, and `SESSION_COOKIE_SAMESITE='Lax'` blocks cross-site cookie-bearing POSTs, so this is not a live CSRF hole; 08 owns the session/CSRF contract and 20 owns the deployed cookie policy. Recorded, not changed.
- **04/05 shared file**: this work order patched `blueprints/questionnaires.py` (toggle parsing, trial fallback, delete status). No other handler was touched; `_parse_rules_payload` keeps its required-rules behaviour for save/validate.
- **06 reconciliation**: manual assignment creation against a deactivated questionnaire returns 400 `该问卷已停用` (verified). Deactivating the bank does **not** touch already-issued tasks: a `pending` assignment stayed `pending` and its one-time link still opened and accepted a submission while the questionnaire was inactive, which matches the bank copy "停用后不再创建新的问卷任务". No change requested.
- **07 → 12/10 consumers**: scores stay in `QuestionnaireScore.result_json`, exposed through `list_student_scores` → `/students/<code>/api/profile` `questionnaire_scores`. Key set served and consumed: `dimensions[{name, group, score, min, max, answered, item_count, band{label, advice, tone}}]`, `total` (`null` for questionnaires without a total rule), `flags[{id, label, question, value, answer}]`, `version`, `flagged`, `reviewed_at/by`. Verified against a seed `Q-STRESS-01` submission (total 150, 重度压力) reaching the profile API and `student_360.html`'s `score_table` macro.
- **Student independence**: `/q/<token>` and `/student/*` use their own session keys. A submission through `/q/<token>` from a client with no staff session stored one response (`submitted_via=link`) and one score; a second POST to the same token returned 400 and left one stored response and one score row.
- **Scores are not shown to students** (`student_home`, `student_form` never read score rows), consistent with `test_student_home_shows_pending_count_and_no_scores`.

## Environment, seeds and baseline

- Baseline before changes, without seeds: `python -m pytest -q test_stage6_questionnaire_bank.py test_questionnaire_scoring.py` → **77 passed, 4 skipped**. Skips are `test_questionnaire_scoring.py` seed tests: "题库 seed 被 .gitignore 忽略，当前检出没有".
- With the approved seeds copied from the main checkout (`questionnaires_seed/`, untracked in this worktree), the same command → **81 passed, 0 skipped**.
- After the fixes, the same two suites plus the adjacent questionnaire packages → **116 passed, 0 skipped** (`test_stage6_questionnaire_bank.py test_questionnaire_scoring.py test_app_questionnaires_page.py test_questionnaire_deletion.py test_dp15_student_access.py test_student_questionnaire_ui.py`). Guard/visibility cross-check → **109 passed** (`test_privacy_gates.py test_app_questionnaires_page.py test_account_visibility.py`).
- Seed identity used (`sha256`, first 12): `_rules_v1.json 454d9dead0cf` (version 1, 5 rules, note "初始识别规则 v1 …"), `Q-ANX-01 c5b97e39279d`, `Q-DEP-01 384445ed4057`, `Q-ERQ-CERQ-01 51184670aa9f`, `Q-IAD-01 a659cdcd4817`, `Q-SOC-01 17319beda2ae`, `Q-STRESS-01 bc6d74135fd6`.
- Live check: Flask on `127.0.0.1:5099` with `DATABASE_URL=sqlite:////tmp/flash07-live/app.db` (fixture staff `flash07-admin` / `flash07-adv` / `flash07-view`, 6 seed questionnaires, one synthetic student + report). Browser walkthrough covers admin list/preview/toggle persistence, viewer denial ("问卷题库仅对管理员与顾问开放。当前账号无法查看题库内容。"), and advisor read-only (rows and preview, no toggle button).
- Test skips and gaps to carry forward: the seed-backed scoring tests still skip on a checkout without `questionnaires_seed/`, so CI on a clean clone will not exercise `test_seed_question_dimensions_match_excel_item_by_item` or `RULES`/seed reconciliation; the live check used the Flask dev server, not Gunicorn behind Nginx (20 owns proxy behaviour).

## Changes on this branch

- [blueprints/questionnaires.py](../../blueprints/questionnaires.py): `_parse_active_flag`, explicit-boolean toggle, published-rules fallback in `api_rules_try`, 404 for a missing rule version on delete.
- [test_stage6_questionnaire_bank.py](../../test_stage6_questionnaire_bank.py): 9 new tests covering toggle input validation, draft-save-then-blocked-publish, the published-version invariant, trial fallback/scope, delete contract and the read/write role split.

Reproduce:

```sh
cd .worktrees/flash-07-bank
python -m pytest -q test_stage6_questionnaire_bank.py test_questionnaire_scoring.py
```
