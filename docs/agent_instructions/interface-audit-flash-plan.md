# Profiling release interface audit · Flash work orders

Use this plan from the profiling release checkout. The [interface inventory](interface-audit-inventory.md) assigns every registered Flask route and application method to one of 20 work orders. It also lists the staff browser routes behind the Flask catch-all and the concrete family assets. Audit the family launch path first, then complete the rest of the deployed Flask service. The scope is the Gunicorn app, its browser clients, and its Nginx edge in this release.

## Release candidate and coordination

1. Record the candidate commit and build identity. The inventory was captured from `048565c` plus local family changes. At capture, the local `origin/main` was three commits ahead at `7729ce1` and changed staff behavior in booking, handoff, office visibility and linked student workflows. Preserve the family changes when preparing the merged candidate. Refresh the route inventory and assign any new rules before dispatch. Also review changed handlers and callers where the path stayed the same.
2. Dispatch Flash 01–08 and 20 first. Flash 09 starts with student search and roster behavior consumed by booking and handoff. Dispatch the rest against the same candidate. Each work order owns the interface rows in its inventory section.
3. Give each agent an isolated checkout and fresh fixture database. Agents can inspect dependencies across work orders. Coordinate patches to shared files such as `app_utils.py`, `db.py`, `blueprints/tools.py`, and `questionnaire_store.py` with the integrator. Agree on the intended contract before changing a public payload, state transition, or access rule.
4. Integrate accepted fixes, rebuild the staff frontend, and rerun cross-work-order journeys. The [family handoff](parent-student-client-handoff.md) remains the visual and end-to-end acceptance spec.

Refresh the Flask method and path list from the candidate with a fresh database:

```sh
audit_dir=$(mktemp -d)
DATABASE_URL="sqlite:///${audit_dir}/routes.db" python -m flask --app app routes --all-methods
```

## Instructions for every Flash agent

- Implement fixes for the current interface. Start the staff browser walkthrough from `/app/` or the active role-filtered navigation. The redesigned public booking and student pages, server-rendered tools reached through the current workflow, and supported external APIs are also current surfaces. Confirm the actual caller before proposing changes. A server-rendered page or an older URL prefix can still be active.
- Keep legacy-only pages, redirects and APIs in the inventory for compatibility evidence. Use read-only checks for legacy-only interfaces and report findings there for a separate decision. If a shared API needs a fix for a current caller, reproduce it through that caller and check compatibility separately. Older records still used by a current screen are part of the current workflow.
- Work through every assigned registry row and each application method. Trace the real caller or identify it as a documented external interface, redirect, compatibility alias, asset, or route with no identified caller. Follow aliases to their destination and check HTTP method and status behavior when relevant. Compare frontend parsing with the actual response keys, types, content type and error body.
- Use the repo pytest database isolation. For live Flask or subprocess checks, set `DATABASE_URL` to a fresh temporary SQLite path **before import**. Use synthetic students, staff, tokens, files and booking records. Use local stubs for external providers. Check deployment-only behavior on an authorized staging candidate with its normal proxy and database configuration.
- For current operations, confirm the permitted role, office and record scope. Use fixture requests to verify the supported success path and relevant errors, including the absence of writes after rejected inputs. For writes, verify the database result and expected behavior on duplicate submission, interruption, or concurrent calls where the contract promises it. For reads, assert the expected fields, redirects, pagination or cache behavior as applicable.
- Run the assigned baseline first. Add focused coverage for a reproducible gap. Use a real browser where state, form submission, generated links, route navigation, downloads or layout matter. Record any test skip, fixture dependency and environment gap.
- Return one row per application method and route. Include caller, expected role, input and response contract, test or reproduction command, result, and issue or fix reference. Mark rows as **pass**, **fail**, **blocked**, or **needs contract decision**. A code read by itself does not satisfy a runtime acceptance check. Never include real student data, credentials, or complete share tokens in the report.

## Flash 01 · Public booking

- Open generic `/booking` and a signed invite issued by Flash 02. Trace locations → month → day slots → booking. Verify active offices, Beijing time, date boundaries, disabled/full slots, stable selection during office changes, equal time buttons, and two-hour copy at desktop and 393 px.
- Submit fixture records with and without school and notes. Match returned booking and student IDs to persisted records and verify the chosen office and start time. Fill a slot after selection and verify the browser keeps inputs while refreshing availability. Check an office with no available dates, missing required fields and the invite reuse message.
- Verify the disclosure and validation error say **用户安全手册**. The body is an intentionally retained placeholder. The current form requires the checkbox and sends `consent: true`, while `POST /api/booking` does not read that field. Record the observed contract and flag any proposed server-side consent requirement for a product decision.
- Baseline: `python -m pytest -q test_s5_booking.py test_task_h_offices.py`.

## Flash 02 · Staff booking and availability

- Use `/app/booking` to cover calendar, office filters, staffing, assessor schedules, internal booking, assignment, cancellation, completion and deletion. Compare staff-only fields with the family availability response. Trace the effects of schedule changes on the public month and day views (01). Record legacy booking entry points as compatibility evidence.
- Issue a referral invite and pass the exact returned path to 01 and 03. Confirm office, source, requester and staff attribution after redemption. Exercise eligible versus out-of-office staff, duplicate request IDs, capacity or schedule conflicts, and the state visible after refresh.
- Baseline: `python -m pytest -q test_s5_booking.py test_s5_booking_handoff.py test_task_h_offices.py`.

## Flash 03 · Front-desk and account handoff

- Follow `/app/handoff` through the booking list, booking detail, account creation and password reset. Test the front-desk current-day and office filters against admin and advisor access. Check linked student ID, existing-account behavior, credential display and copy behavior, and the exact `portal_url`.
- Handoff the fixture login to 04, then confirm both the login result and effects of a reset. Check a retry of account creation yields the same account and a readable UI state.
- Baseline: `python -m pytest -q test_s5_booking_handoff.py test_task_h_offices.py test_login_platforms.py`.

## Flash 04 · Student account questionnaires

- Use issued credentials to test login form and JSON contracts, redirect, invalid credentials, logout and assignment ownership. Review how the student home summarizes assigned, in-progress and submitted work.
- Complete an assigned questionnaire through the wizard and the native form fallback. Verify missing-required validation, keyboard focus, draft resume after clearing local browser storage, cloud save, failure and retry, and raw responses tied to the correct assignment. Exercise offline recovery and server rejection before the success screen.
- Baseline: `python -m pytest -q test_dp15_student_access.py test_student_questionnaire_ui.py test_questionnaire_scoring.py`.

## Flash 05 · One-time questionnaire links

- Use the exact issued URL from 06 in a fresh browser context. Check form, draft, submit, expiration, replacement, and used-link states. Exercise the native form fallback and JSON response contract.
- Verify a saved draft resumes on the same assignment and that the successful response is linked to the correct student and marked as link delivery. Confirm a second submission leaves one stored raw response.
- Baseline: `python -m pytest -q test_dp15_student_access.py test_student_questionnaire_ui.py test_questionnaire_deletion.py`.

## Flash 06 · Assignment and distribution

- Use the assignment list and student profile to create tasks, confirm delivery by account, link and both, send all, review, reject, delete, reissue and reset. Verify task state transitions, repeated actions, package fields and staff scope for raw responses. Test empty lists and existing accounts.
- Verify generated URLs carry the candidate proxy’s scheme and host. Pass the actual login and token paths to 04 and 05. Keep the distinction between account handoff (03) and questionnaire distribution.
- Baseline: `python -m pytest -q test_app_questionnaires_page.py test_questionnaire_deletion.py test_dp15_student_access.py`.

## Flash 07 · Questionnaire bank and scoring rules

- Open the bank, toggle questionnaire availability, and reconcile the bank with assignment creation in 06. Exercise scoring rule list, version, save, validation, trial, publish and deletion. Verify invalid rules leave the active version consistent and dashboard/profile consumers read the intended result.
- Run all seed-backed scoring tests with the approved seeds from the main checkout if necessary. Record which seed version was used. Verify public student responses do not depend on staff access.
- Baseline: `python -m pytest -q test_stage6_questionnaire_bank.py test_questionnaire_scoring.py`.

## Flash 08 · Staff identity, roles and system administration

- Cover staff sign-in/out, platform landing, account profile and password changes, API docs, user and office administration, and legacy redirects. Use the actual role and office settings UI and its API responses. Check changes to a staff member’s scope in a fresh and an existing session. Verify final-admin and self-account protections.
- Coordinate the shared role/scope matrix and session behavior with 02, 03, 09, 10 and 20. Include staff and student sessions on the same browser origin.
- Baseline: `python -m pytest -q test_login_platforms.py test_account_password.py test_account_visibility.py test_guard_hardening.py`.

## Flash 09 · Student roster and profiling workbench

- Start with staff booking’s student search. Trace roster, create/rename/delete, workspace progress, summary and workbench queue through each backing API. Test same-name fixtures, pagination and search, empty state, office and advisor scope, and status changes propagated into workbench and navigation.
- Baseline: `python -m pytest -q test_profiling_api.py test_profiling_workbench_api.py test_profiling_stages.py test_student_360_context.py test_profile_visibility_ui.py`.

## Flash 10 · Student profile and Y4 uploads

- Walk each profile tab from `/app/students/:code` and reconcile its API payloads with the same student across booking, questionnaires, minutes, 6AM and reports. Exercise Y4 file selection, upload/read/build/download, retry, failed processing and new assessment round. Check file names, content types, old records, and no stale state after switching records.
- Baseline: `python -m pytest -q test_profiling_profile_api.py test_student_360_context.py test_profile_visibility_ui.py test_y4_upload.py test_y4_readable.py test_six_am_pdf.py`.

## Flash 11 · Y4 generation and report files

- Start at the current case report actions and active generator. Cover preview, chunk upload assembly, job lifecycle, export and authenticated file delivery. Check report formats, interpretation and edits against fixtures. Verify partial failure/retry, report deletion effects and correct report-to-student linkage. Stub model calls. Record the legacy direct-generation route as compatibility evidence.
- Carry forward Flash 10’s findings where they appear in the current Y4 画像 or 报告与文件 tabs. In particular, reproduce the older-record PDF download and report-round selection from `/app/students/:code`. Agree on the shared report-selection contract with 09, 10 and 12.
- Baseline: `python -m pytest -q test_upload_chunks.py test_pipeline.py test_y4_2_report.py test_report_value_edits.py test_privacy_gates.py`.

## Flash 12 · Insights and 6AM

- Start with the current case 6AM tab and active dashboard and signals destinations. Check counts, rule redirects, model/export and report/cohort calculations used by these workflows. Test zero-data and partially available inputs, review and regeneration state, and consistency between report UI and JSON/Markdown representations. Keep bulk reruns confined to fixtures. Inspect the standalone 6AM screens for compatibility.
- Baseline: `python -m pytest -q test_six_am_v06_api.py test_six_am_v2_page.py test_sixam_tab.py test_nav_workbench.py`.

## Flash 13 · Minutes, Growth Talk and prompt tools

- Start minutes work in `/app/minutes` and follow the current entry points for Growth Talk and Prompt Lab. Cover transcript import, minutes list/detail/update/delete, DOCX output and Growth Talk processing. Test uploads, provider failure using stubs, polling, retry and output file metadata. Exercise prompt tool save/evaluate/export using temporary fixture configuration.
- Baseline: `python -m pytest -q test_growth_talk_routes.py test_growth_talk_upload.py test_growth_talk_jobs.py test_growth_talk_pdf.py test_prompt_hotfix.py`. Also run `node --test frontend/src/pages/minutes/migration.test.mjs` on the merged candidate if present.

## Flash 14 · First Touch and Copilot

- Use `/app/first-touch/students/:sid` and destinations reached through the current navigation to traverse session creation, phased changes, source upload, drafts, chats, generated projects and report prepare/preview/confirm/PDF. Validate pending/failed job status with provider stubs. Check reload and draft recovery, consistent student IDs, archive entries and activity hub output.
- Baseline: `python -m pytest -q test_copilot_routes.py test_copilot_report.py test_copilot_gapfixes.py test_ft_v3_workspace.py test_ft_v3_session.py test_ft_v6_fixups.py`.

## Flash 15 · M1 preparation

- Cover M1 roster, mentor filters, prep creation, edit, sources, document save, acknowledgments, print/export and generation. Compare eligibility and displayed roster to the API. Verify finalization and reopening, status after job retry, and the shared prep-to-report transition with 16.
- Baseline: `python -m pytest -q test_m1_api.py test_m1_pages.py test_m1_roster.py test_m1_boot.py test_m1_workflow_readiness.py`.

## Flash 16 · M1 session reports

- Run report generation from synthetic transcripts. Exercise speaker settings, transcript uploads, evidence views, document revisions, review acknowledgments, approval, publication, reopen and print. Verify pending state, persisted versions and the intended visibility of generated and released artifacts.
- Baseline: `python -m pytest -q test_m1_report_flow.py test_m1_report_uploads.py test_m1_report_revision.py test_m1_report_print.py test_m1_report_nonblocking.py`.

## Flash 17 · M1 plan authoring and delivery

- Walk eligibility, creation, inputs/brief, versioned document edits, file handling, generation, goal fill, personal summary, approval and parent-facing delivery. Check missing prerequisite data, edits on old fixtures, and updates that arrive after the viewed version. Verify generated files and browser print views against the intended audience. Record deprecated paths and aliases as compatibility evidence.
- Baseline: `python -m pytest -q test_m1dp_api.py test_m1dp_pages_internal.py test_m1dp_pages_parent.py test_m1dp_pipeline.py test_dp16_authoring.py test_dp16_session_pdf.py`.

## Flash 18 · M1 plan collaboration and teams

- Use two fixture staff sessions to test collaboration/presence, team changes, lease acquisition/renew/release/takeover and section patching. Verify stale revisions, write conflicts and lease expiry preserve consistent document state. Reconcile action availability with the allowed role in both sessions.
- Baseline: `python -m pytest -q test_dp13_cb_contract.py test_dp13_cb_state.py test_dp13_collab.py test_dp13_ui.py`.

## Flash 19 · External API and partner integrations

- Verify the documented v1 methods, explicit OPTIONS, output representations, API client identity, and caching with fixture credentials. Walk partner availability/reservation/idempotency and approved result delivery/withdrawal. Assert external partner scope and staff-only release operations with two fixture partner identities. Reconcile shared office slot outcomes with 01 and 02.
- Baseline: `python -m pytest -q test_api_v1_e4_protocol_cache.py test_api_v1_growth_talk.py test_partner_auth.py test_partner_reservations.py test_partner_results.py test_partner_y4_integration.py`.

## Flash 20 · Application entry points, assets and deployment

- Compare the candidate route map with the inventory and reconcile the staff SPA paths. Build with `npm run build` in `frontend/` and verify corresponding assets are shipped. Verify candidate Nginx/Gunicorn configuration, deployed revision, staff app deep links, boot, redirects and asset caching; check both public and staff sessions where appropriate.
- Fetch each concrete family stylesheet, PNG, logo and Alpine script anonymously. Require HTTP 200 with the expected CSS, PNG or JavaScript content type. The redesigned family pages declare `/branding/logo_color.png` as their icon. Use that URL when refreshing the earlier Flash 20 favicon evidence. Open booking, student login and an authorized fixture token URL through staging to confirm deployed assets and generated links resolve correctly. The earlier production baseline returned 404 for all three redesign stylesheets, which makes this a specific post-deploy check.
- Baseline: `python -m pytest -q test_app_shell.py test_login_platforms.py test_guard_hardening.py` plus the frontend build and staging browser run.

## Integrator acceptance

- Every inventory binding has an owner and a disposition backed by evidence. Review each unresolved fail, blocker and contract decision before authorizing rollout. Update the inventory for candidate changes and rerun affected packages against the integrated build.
- For each fix, require the current route, current caller, and matching browser or supported API evidence. Review patches to legacy-only surfaces separately before integration.
- Repeat the linked journeys on staging using synthetic records. Cover generic booking and staff-generated invite → receipt → staff handoff → student sign-in → questionnaire submit; staff distribution → one-time link → submit → used-link screen; office availability changes → public availability; and public routes/assets → proxy → candidate build. Verify stored records and staff visibility after each write.
- Run the focused family suite plus each affected domain’s baseline. Record results, skips with reasons, candidate build and deployment details, and any difference observed in staging. Include the known **用户安全手册** placeholder in the release notes.
- After an authorized production rollout, check the public booking/login pages and asset URLs anonymously. Confirm a test transaction only when a production synthetic-data procedure has been approved. Record the smoke result separately from staging acceptance.
