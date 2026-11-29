# Profiling release interface inventory

Verified against Flask’s registered URL map on the integrated `profiling-stage6-release` candidate based on `7729ce1`. The route and method set matches the 2026-11-29 baseline. Source links point to the integrated handlers.

**326 Flask rules · 329 application method bindings · 313 Flask endpoints.** Rules retain aliases, parameter converters and method distinctions. Group IDs are primary owners in the [Flash interface audit plan](interface-audit-flash-plan.md).

The Methods column lists the actual Flask methods. HEAD on GET and automatically generated OPTIONS are included in the table and excluded from the application binding total. Explicit OPTIONS is counted. The route table covers the Gunicorn `app:app` entry point in `y4_report.service`.

| Flash | Work order | Flask rules | Method bindings |
| --- | --- | ---: | ---: |
| 01 | [Public booking](#flash-01-public-booking) | 5 | 5 |
| 02 | [Staff booking and availability](#flash-02-staff-booking-and-availability) | 15 | 16 |
| 03 | [Front-desk and account handoff](#flash-03-front-desk-and-account-handoff) | 4 | 4 |
| 04 | [Student account workflows](#flash-04-student-account-workflows) | 6 | 7 |
| 05 | [One-time questionnaire links](#flash-05-one-time-questionnaire-links) | 3 | 3 |
| 06 | [Questionnaire assignment and distribution](#flash-06-questionnaire-assignment-and-distribution) | 13 | 13 |
| 07 | [Questionnaire bank and scoring rules](#flash-07-questionnaire-bank-and-scoring-rules) | 10 | 10 |
| 08 | [Staff identity, roles and system administration](#flash-08-staff-identity-roles-and-system-administration) | 17 | 17 |
| 09 | [Student roster and profiling workbench](#flash-09-student-roster-and-profiling-workbench) | 14 | 14 |
| 10 | [Student profile and Y4 uploads](#flash-10-student-profile-and-y4-uploads) | 18 | 18 |
| 11 | [Y4 generation and report files](#flash-11-y4-generation-and-report-files) | 22 | 22 |
| 12 | [Insights and 6AM](#flash-12-insights-and-6am) | 21 | 21 |
| 13 | [Minutes, Growth Talk and prompt tools](#flash-13-minutes-growth-talk-and-prompt-tools) | 27 | 27 |
| 14 | [First Touch and Copilot](#flash-14-first-touch-and-copilot) | 28 | 28 |
| 15 | [M1 preparation](#flash-15-m1-preparation) | 29 | 29 |
| 16 | [M1 session reports](#flash-16-m1-session-reports) | 17 | 17 |
| 17 | [M1 plan authoring and delivery](#flash-17-m1-plan-authoring-and-delivery) | 36 | 36 |
| 18 | [M1 plan collaboration and teams](#flash-18-m1-plan-collaboration-and-teams) | 10 | 11 |
| 19 | [External API and partner integrations](#flash-19-external-api-and-partner-integrations) | 17 | 17 |
| 20 | [Application entry points, assets and deployment](#flash-20-application-entry-points-assets-and-deployment) | 14 | 14 |

## Browser routes inside the staff app

`/app/<path:rest>` is one Flask rule. These client paths are declared in [App.tsx](../../frontend/src/App.tsx) and have their own screen checks.

| Paths | Flash |
| --- | --- |
| `/app/`, `/app/kit`, unknown `/app/*` | 20 |
| `/app/booking` | 02 |
| `/app/handoff` | 03 |
| `/app/questionnaires` | 06 |
| `/app/questionnaire-bank` | 07 |
| `/app/users`, `/app/settings` | 08 |
| `/app/students`, `/app/flow`, `/app/workbench` | 09 |
| `/app/students/:code` | 10 |
| `/app/minutes` | 13 |
| `/app/first-touch/students/:sid` | 14 |

## Public asset and proxy checks

- Flash 20 expands the Flask static rule into `/static/client.css`, `/static/booking.css`, `/static/student.css`, `/static/booking-landscape.png`, and `/static/journal-landscape.png`. Check these individually alongside the family icon at `/branding/logo_color.png`, `/branding/logo_inline.png`, and `/student/assets/alpine-3.14.9.min.js`. Resolve the concrete `/app/assets/*` URLs from the candidate build. The shared `/favicon.ico` route is a separate compatibility check.
- Flash 20 checks the Nginx HTTP-to-HTTPS redirect, the ACME path in [nginx_y4.conf](../../nginx_y4.conf), HTTPS forwarding to the Gunicorn socket, the deployed revision, and the matching staff frontend build.
- Flash 02 and 03 verify generated links use the browser origin and the exact paths returned by Flask. Flash 06 verifies the distribution origin through the candidate proxy.

## Registered Flask routes

### Flash 01 Public booking

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/availability` | [`tools.api_get_availability`](../../blueprints/tools.py#L1342) |
| GET, HEAD, OPTIONS | `/api/availability/month` | [`tools.api_availability_month`](../../blueprints/tools.py#L1374) |
| OPTIONS, POST | `/api/booking` | [`tools.api_booking`](../../blueprints/tools.py#L888) |
| GET, HEAD, OPTIONS | `/api/locations` | [`tools.api_locations`](../../blueprints/tools.py#L773) |
| GET, HEAD, OPTIONS | `/booking` | [`tools.booking_page`](../../blueprints/tools.py#L674) |

### Flash 02 Staff booking and availability

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/admin/bookings` | [`tools.admin_bookings_page`](../../blueprints/tools.py#L954) |
| GET, HEAD, OPTIONS, POST | `/api/assessor/availability` | [`tools.api_assessor_availability`](../../blueprints/tools.py#L1270) |
| OPTIONS, POST | `/api/availability` | [`tools.api_set_availability`](../../blueprints/tools.py#L1412) |
| OPTIONS, POST | `/api/availability/bulk` | [`tools.api_availability_bulk`](../../blueprints/tools.py#L1435) |
| DELETE, OPTIONS | `/api/booking/<int:booking_id>` | [`tools.api_delete_booking`](../../blueprints/tools.py#L1462) |
| GET, HEAD, OPTIONS | `/api/booking/<int:booking_id>/assessor-candidates` | [`tools.api_booking_assessor_candidates`](../../blueprints/tools.py#L1239) |
| OPTIONS, POST | `/api/booking/<int:booking_id>/assign` | [`tools.api_booking_assign`](../../blueprints/tools.py#L1250) |
| OPTIONS, POST | `/api/booking/<int:booking_id>/cancel` | [`tools.api_booking_cancel`](../../blueprints/tools.py#L986) |
| OPTIONS, POST | `/api/booking/<int:booking_id>/complete` | [`tools.api_booking_complete`](../../blueprints/tools.py#L976) |
| GET, HEAD, OPTIONS | `/api/bookings` | [`tools.api_bookings`](../../blueprints/tools.py#L961) |
| GET, HEAD, OPTIONS | `/api/bookings/availability/month` | [`tools.api_internal_availability_month`](../../blueprints/tools.py#L1380) |
| OPTIONS, POST | `/api/bookings/invite` | [`tools.api_booking_invite`](../../blueprints/tools.py#L873) |
| OPTIONS, POST | `/api/bookings/staff` | [`tools.api_booking_staff`](../../blueprints/tools.py#L1049) |
| GET, HEAD, OPTIONS | `/api/bookings/week` | [`tools.api_bookings_week`](../../blueprints/tools.py#L996) |
| GET, HEAD, OPTIONS | `/tools/bookings` | [`tools.admin_bookings_page`](../../blueprints/tools.py#L954) |

### Flash 03 Front-desk and account handoff

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/booking/<int:booking_id>/handoff` | [`tools.api_booking_handoff`](../../blueprints/tools.py#L1161) |
| OPTIONS, POST | `/api/booking/<int:booking_id>/handoff/account` | [`tools.api_booking_handoff_account`](../../blueprints/tools.py#L1173) |
| OPTIONS, POST | `/api/booking/<int:booking_id>/handoff/reset` | [`tools.api_booking_handoff_reset`](../../blueprints/tools.py#L1199) |
| GET, HEAD, OPTIONS | `/api/handoff/bookings` | [`tools.api_handoff_bookings`](../../blueprints/tools.py#L1119) |

### Flash 04 Student account workflows

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/student/home` | [`questionnaires.student_home`](../../blueprints/questionnaires.py#L708) |
| GET, HEAD, OPTIONS, POST | `/student/login` | [`questionnaires.student_login`](../../blueprints/questionnaires.py#L664) |
| OPTIONS, POST | `/student/logout` | [`questionnaires.student_logout`](../../blueprints/questionnaires.py#L701) |
| GET, HEAD, OPTIONS | `/student/q/<int:aid>` | [`questionnaires.student_form`](../../blueprints/questionnaires.py#L728) |
| OPTIONS, POST | `/student/q/<int:aid>/draft` | [`questionnaires.student_draft`](../../blueprints/questionnaires.py#L747) |
| OPTIONS, POST | `/student/q/<int:aid>/submit` | [`questionnaires.student_submit`](../../blueprints/questionnaires.py#L755) |

### Flash 05 One-time questionnaire links

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/q/<token>` | [`questionnaires.link_form`](../../blueprints/questionnaires.py#L556) |
| OPTIONS, POST | `/q/<token>/draft` | [`questionnaires.link_draft`](../../blueprints/questionnaires.py#L590) |
| OPTIONS, POST | `/q/<token>/submit` | [`questionnaires.link_submit`](../../blueprints/questionnaires.py#L619) |

### Flash 06 Questionnaire assignment and distribution

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/questionnaires/assignments` | [`questionnaires.api_assignments`](../../blueprints/questionnaires.py#L103) |
| OPTIONS, POST | `/api/questionnaires/assignments` | [`questionnaires.api_create_assignment`](../../blueprints/questionnaires.py#L133) |
| DELETE, OPTIONS | `/api/questionnaires/assignments/<int:aid>` | [`questionnaires.api_delete_assignment`](../../blueprints/questionnaires.py#L229) |
| OPTIONS, POST | `/api/questionnaires/assignments/<int:aid>/confirm` | [`questionnaires.api_confirm_assignment`](../../blueprints/questionnaires.py#L171) |
| OPTIONS, POST | `/api/questionnaires/assignments/<int:aid>/flag-review` | [`questionnaires.api_flag_review`](../../blueprints/questionnaires.py#L205) |
| GET, HEAD, OPTIONS | `/api/questionnaires/assignments/<int:aid>/package` | [`questionnaires.api_assignment_package`](../../blueprints/questionnaires.py#L265) |
| OPTIONS, POST | `/api/questionnaires/assignments/<int:aid>/reissue` | [`questionnaires.api_reissue_assignment`](../../blueprints/questionnaires.py#L241) |
| OPTIONS, POST | `/api/questionnaires/assignments/<int:aid>/reject` | [`questionnaires.api_reject_assignment`](../../blueprints/questionnaires.py#L217) |
| OPTIONS, POST | `/api/questionnaires/assignments/<int:aid>/reset-password` | [`questionnaires.api_reset_password`](../../blueprints/questionnaires.py#L253) |
| GET, HEAD, OPTIONS | `/api/questionnaires/assignments/<int:aid>/response` | [`questionnaires.api_assignment_response`](../../blueprints/questionnaires.py#L274) |
| OPTIONS, POST | `/api/questionnaires/students/<int:student_id>/send-all` | [`questionnaires.api_send_all_to_student`](../../blueprints/questionnaires.py#L188) |
| GET, HEAD, OPTIONS | `/questionnaires` | [`questionnaires.questionnaires_page`](../../blueprints/questionnaires.py#L80) |
| GET, HEAD, OPTIONS | `/questionnaires/assignments` | [`questionnaires.assignments_page`](../../blueprints/questionnaires.py#L86) |

### Flash 07 Questionnaire bank and scoring rules

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/questionnaires/bank` | [`questionnaires.api_bank`](../../blueprints/questionnaires.py#L293) |
| OPTIONS, POST | `/api/questionnaires/bank/<int:qid>/toggle` | [`questionnaires.api_bank_toggle`](../../blueprints/questionnaires.py#L321) |
| GET, HEAD, OPTIONS | `/api/questionnaires/rules` | [`questionnaires.api_rules`](../../blueprints/questionnaires.py#L335) |
| OPTIONS, POST | `/api/questionnaires/rules` | [`questionnaires.api_rules_save`](../../blueprints/questionnaires.py#L358) |
| GET, HEAD, OPTIONS | `/api/questionnaires/rules/<int:vid>` | [`questionnaires.api_rule_version`](../../blueprints/questionnaires.py#L345) |
| OPTIONS, POST | `/api/questionnaires/rules/<int:vid>/delete` | [`questionnaires.api_rules_delete`](../../blueprints/questionnaires.py#L441) |
| OPTIONS, POST | `/api/questionnaires/rules/<int:vid>/publish` | [`questionnaires.api_rules_publish`](../../blueprints/questionnaires.py#L423) |
| OPTIONS, POST | `/api/questionnaires/rules/try` | [`questionnaires.api_rules_try`](../../blueprints/questionnaires.py#L381) |
| OPTIONS, POST | `/api/questionnaires/rules/validate` | [`questionnaires.api_rules_validate`](../../blueprints/questionnaires.py#L372) |
| GET, HEAD, OPTIONS | `/questionnaires/bank` | [`questionnaires.bank_page`](../../blueprints/questionnaires.py#L93) |

### Flash 08 Staff identity, roles and system administration

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/account` | [`auth.api_account_profile`](../../blueprints/auth.py#L143) |
| OPTIONS, POST | `/api/account/password` | [`auth.api_account_password`](../../blueprints/auth.py#L161) |
| GET, HEAD, OPTIONS | `/api/admin/check` | [`auth.api_admin_check`](../../blueprints/auth.py#L191) |
| OPTIONS, POST | `/api/admin/login` | [`auth.api_admin_login`](../../blueprints/auth.py#L82) |
| OPTIONS, POST | `/api/admin/logout` | [`auth.api_admin_logout`](../../blueprints/auth.py#L112) |
| GET, HEAD, OPTIONS | `/api/admin/version` | [`system.api_admin_version`](../../blueprints/system.py#L216) |
| GET, HEAD, OPTIONS | `/api/docs` | [`system.api_docs`](../../blueprints/system.py#L32) |
| GET, HEAD, OPTIONS | `/api/users` | [`system.api_users_list`](../../blueprints/system.py#L54) |
| OPTIONS, POST | `/api/users` | [`system.api_users_create`](../../blueprints/system.py#L66) |
| DELETE, OPTIONS | `/api/users/<int:user_id>` | [`system.api_users_delete`](../../blueprints/system.py#L167) |
| OPTIONS, PUT | `/api/users/<int:user_id>` | [`system.api_users_update`](../../blueprints/system.py#L90) |
| GET, HEAD, OPTIONS | `/healthz` | [`system.healthz`](../../blueprints/system.py#L204) |
| GET, HEAD, OPTIONS | `/login` | [`auth.login_page`](../../blueprints/auth.py#L17) |
| GET, HEAD, OPTIONS | `/logout` | [`auth.logout`](../../blueprints/auth.py#L118) |
| GET, HEAD, OPTIONS | `/platforms` | [`auth.platforms_page`](../../blueprints/auth.py#L70) |
| GET, HEAD, OPTIONS | `/system/settings` | [`system.system_settings_page`](../../blueprints/system.py#L45) |
| GET, HEAD, OPTIONS | `/system/users` | [`system.system_users_page`](../../blueprints/system.py#L36) |

### Flash 09 Student roster and profiling workbench

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/profiling/students` | [`workspace.api_profiling_students`](../../blueprints/workspace.py#L200) |
| OPTIONS, POST | `/api/profiling/students` | [`workspace.api_create_profiling_student`](../../blueprints/workspace.py#L223) |
| DELETE, OPTIONS | `/api/profiling/students/<code>` | [`workspace.api_delete_profiling_student`](../../blueprints/workspace.py#L257) |
| GET, HEAD, OPTIONS | `/api/profiling/students/<code>` | [`workspace.api_profiling_student`](../../blueprints/workspace.py#L291) |
| GET, HEAD, OPTIONS | `/api/profiling/students/<code>/progress` | [`workspace.api_profiling_student_progress`](../../blueprints/workspace.py#L277) |
| GET, HEAD, OPTIONS | `/api/profiling/students/<code>/schedule` | [`workspace.api_profiling_student_schedule`](../../blueprints/workspace.py#L353) |
| GET, HEAD, OPTIONS | `/api/profiling/students/<code>/y4` | [`workspace.api_profiling_student_y4`](../../blueprints/workspace.py#L387) |
| GET, HEAD, OPTIONS | `/api/profiling/workbench` | [`workspace.api_profiling_workbench`](../../blueprints/workspace.py#L641) |
| GET, HEAD, OPTIONS | `/api/students` | [`students.api_students`](../../blueprints/students.py#L53) |
| DELETE, OPTIONS | `/api/students/<int:student_id>` | [`students.api_delete_student`](../../blueprints/students.py#L149) |
| OPTIONS, PUT | `/api/students/<int:student_id>` | [`students.api_rename_student`](../../blueprints/students.py#L111) |
| GET, HEAD, OPTIONS | `/api/students/search` | [`students.api_student_search`](../../blueprints/students.py#L74) |
| GET, HEAD, OPTIONS | `/students` | [`students.students_page`](../../blueprints/students.py#L34) |
| GET, HEAD, OPTIONS | `/workspace` | [`workspace.workspace_page`](../../blueprints/workspace.py#L35) |

### Flash 10 Student profile and Y4 uploads

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/students/<int:student_id>/reports` | [`students.api_student_reports`](../../blueprints/students.py#L106) |
| GET, HEAD, OPTIONS | `/students/<code>` | [`students.student_360`](../../blueprints/students.py#L418) |
| GET, HEAD, OPTIONS | `/students/<code>/api/bookings` | [`students.api_student_bookings`](../../blueprints/students.py#L515) |
| GET, HEAD, OPTIONS | `/students/<code>/api/minutes` | [`students.api_student_minutes_by_code`](../../blueprints/students.py#L529) |
| GET, HEAD, OPTIONS | `/students/<code>/api/profile` | [`students.api_student_profile`](../../blueprints/students.py#L438) |
| GET, HEAD, OPTIONS | `/students/<code>/api/questionnaires` | [`students.api_student_questionnaires`](../../blueprints/students.py#L468) |
| GET, HEAD, OPTIONS | `/students/<code>/api/reports` | [`students.api_student_reports_by_code`](../../blueprints/students.py#L459) |
| GET, HEAD, OPTIONS | `/students/<code>/api/six-am` | [`students.api_student_six_am`](../../blueprints/students.py#L544) |
| OPTIONS, POST | `/students/<code>/api/six-am/<int:profile_id>/pdf` | [`students.api_six_am_pdf_generate`](../../blueprints/students.py#L618) |
| GET, HEAD, OPTIONS | `/students/<code>/api/six-am/<int:profile_id>/pdf/file` | [`students.api_six_am_pdf_file`](../../blueprints/students.py#L638) |
| GET, HEAD, OPTIONS | `/students/<code>/api/six-am/pdf-status` | [`students.api_six_am_pdf_status`](../../blueprints/students.py#L603) |
| OPTIONS, POST | `/students/<code>/api/y4/build` | [`students.api_y4_build`](../../blueprints/students.py#L755) |
| GET, HEAD, OPTIONS | `/students/<code>/api/y4/build/file` | [`students.api_y4_build_file`](../../blueprints/students.py#L769) |
| OPTIONS, POST | `/students/<code>/api/y4/jobs/<int:job_id>/retry` | [`students.api_y4_retry`](../../blueprints/students.py#L737) |
| OPTIONS, POST | `/students/<code>/api/y4/new-round` | [`students.api_y4_new_round`](../../blueprints/students.py#L795) |
| OPTIONS, POST | `/students/<code>/api/y4/read` | [`students.api_y4_read`](../../blueprints/students.py#L700) |
| GET, HEAD, OPTIONS | `/students/<code>/api/y4/slots/<slot>/file` | [`students.api_y4_slot_file`](../../blueprints/students.py#L806) |
| GET, HEAD, OPTIONS | `/students/<code>/api/y4/status` | [`students.api_y4_status`](../../blueprints/students.py#L690) |

### Flash 11 Y4 generation and report files

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| OPTIONS, POST | `/api/chat` | [`reports.api_chat`](../../blueprints/reports.py#L860) |
| GET, HEAD, OPTIONS | `/api/export` | [`reports.api_export`](../../blueprints/reports.py#L1437) |
| OPTIONS, POST | `/api/generate` | [`reports.api_generate`](../../blueprints/reports.py#L705) |
| GET, HEAD, OPTIONS | `/api/generate/result` | [`reports.api_generate_result`](../../blueprints/reports.py#L615) |
| OPTIONS, POST | `/api/generate/start` | [`reports.api_generate_start`](../../blueprints/reports.py#L518) |
| GET, HEAD, OPTIONS | `/api/progress` | [`reports.api_progress`](../../blueprints/reports.py#L666) |
| DELETE, OPTIONS | `/api/reports/<int:report_id>` | [`reports.api_delete_report`](../../blueprints/reports.py#L1428) |
| OPTIONS, POST | `/api/reports/<int:report_id>/e4-protocol` | [`reports.api_report_e4_protocol`](../../blueprints/reports.py#L1253) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/evaluation` | [`reports.api_report_evaluation`](../../blueprints/reports.py#L1318) |
| OPTIONS, POST | `/api/reports/<int:report_id>/interpret` | [`reports.api_report_interpret`](../../blueprints/reports.py#L1096) |
| OPTIONS, POST | `/api/reports/<int:report_id>/protocol-md` | [`reports.api_report_protocol_md`](../../blueprints/reports.py#L1194) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/qualification` | [`reports.api_report_qualification`](../../blueprints/reports.py#L1158) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/raw` | [`reports.api_report_raw`](../../blueprints/reports.py#L1069) |
| OPTIONS, POST | `/api/reports/<int:report_id>/regenerate` | [`reports.api_report_regenerate`](../../blueprints/reports.py#L935) |
| OPTIONS, POST | `/api/reports/<int:report_id>/values` | [`reports.api_report_values`](../../blueprints/reports.py#L1030) |
| OPTIONS, POST | `/api/reports/<int:report_id>/y4-2` | [`reports.api_report_y4_2`](../../blueprints/reports.py#L990) |
| OPTIONS, POST | `/api/reports/<int:report_id>/y4-json` | [`reports.api_report_y4_json`](../../blueprints/reports.py#L1226) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/y4-signals` | [`reports.api_report_y4_signals`](../../blueprints/reports.py#L1169) |
| OPTIONS, POST | `/api/upload/chunk` | [`reports.api_upload_chunk`](../../blueprints/reports.py#L460) |
| GET, HEAD, OPTIONS | `/generate` | [`reports.index`](../../blueprints/reports.py#L41) |
| GET, HEAD, OPTIONS | `/output/<path:filename>` | [`reports.download`](../../blueprints/reports.py#L925) |
| GET, HEAD, OPTIONS | `/preview` | [`reports.preview`](../../blueprints/reports.py#L47) |

### Flash 12 Insights and 6AM

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/dashboard/ai-analysis` | [`insights.api_dashboard_ai_analysis`](../../blueprints/insights.py#L49) |
| GET, HEAD, OPTIONS | `/api/dashboard/stats` | [`insights.api_dashboard_stats`](../../blueprints/insights.py#L27) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/six-am` | [`insights.api_report_six_am`](../../blueprints/insights.py#L320) |
| OPTIONS, POST | `/api/reports/<int:report_id>/six-am/generate` | [`insights.api_report_six_am_generate`](../../blueprints/insights.py#L331) |
| OPTIONS, POST | `/api/reports/<int:report_id>/six-am/inputs` | [`insights.api_report_six_am_inputs`](../../blueprints/insights.py#L398) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/six-am/json` | [`insights.api_report_six_am_json`](../../blueprints/insights.py#L598) |
| GET, HEAD, OPTIONS | `/api/reports/<int:report_id>/six-am/reviews` | [`insights.api_report_six_am_reviews_get`](../../blueprints/insights.py#L442) |
| OPTIONS, POST | `/api/reports/<int:report_id>/six-am/reviews` | [`insights.api_report_six_am_reviews`](../../blueprints/insights.py#L457) |
| GET, HEAD, OPTIONS | `/api/six-am/cohort` | [`insights.api_six_am_cohort`](../../blueprints/insights.py#L547) |
| GET, HEAD, OPTIONS | `/api/six-am/model` | [`insights.api_six_am_model`](../../blueprints/insights.py#L302) |
| GET, HEAD, OPTIONS | `/api/six-am/model.md` | [`insights.api_six_am_model_md`](../../blueprints/insights.py#L309) |
| OPTIONS, POST | `/api/six-am/rerun-all` | [`insights.api_six_am_rerun_all`](../../blueprints/insights.py#L613) |
| GET, HEAD, OPTIONS | `/dashboard` | [`insights.dashboard_page`](../../blueprints/insights.py#L20) |
| GET, HEAD, OPTIONS | `/insights/dashboard` | [`insights.dashboard_page`](../../blueprints/insights.py#L20) |
| GET, HEAD, OPTIONS | `/insights/six-am` | [`insights.six_am_page`](../../blueprints/insights.py#L286) |
| GET, HEAD, OPTIONS | `/insights/six-am/board` | [`insights.six_am_rules_redirect`](../../blueprints/insights.py#L293) |
| GET, HEAD, OPTIONS | `/insights/six-am/rules` | [`insights.six_am_rules_redirect`](../../blueprints/insights.py#L293) |
| GET, HEAD, OPTIONS | `/insights/y4-signals` | [`insights.y4_signals_page`](../../blueprints/insights.py#L224) |
| GET, HEAD, OPTIONS | `/six-am` | [`insights.six_am_page`](../../blueprints/insights.py#L286) |
| GET, HEAD, OPTIONS | `/six-am/rules` | [`insights.six_am_rules_redirect`](../../blueprints/insights.py#L293) |
| GET, HEAD, OPTIONS | `/y4-signals` | [`insights.y4_signals_page`](../../blueprints/insights.py#L224) |

### Flash 13 Minutes, Growth Talk and prompt tools

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/growth-talk/reports/<int:report_id>/download.json` | [`growth_talk.api_download_report_json`](../../blueprints/growth_talk.py#L63) |
| GET, HEAD, OPTIONS | `/api/growth-talk/reports/<int:report_id>/download.pdf` | [`growth_talk.api_download_report_pdf`](../../blueprints/growth_talk.py#L80) |
| DELETE, OPTIONS | `/api/minutes/<int:minutes_id>` | [`tools.api_minutes_delete`](../../blueprints/tools.py#L665) |
| GET, HEAD, OPTIONS | `/api/minutes/<int:minutes_id>` | [`tools.api_minutes_detail`](../../blueprints/tools.py#L630) |
| OPTIONS, PUT | `/api/minutes/<int:minutes_id>` | [`tools.api_minutes_update`](../../blueprints/tools.py#L643) |
| GET, HEAD, OPTIONS | `/api/prompt-lab/e4-mapping` | [`tools.prompt_lab_e4_mapping_get`](../../blueprints/tools.py#L1740) |
| OPTIONS, POST | `/api/prompt-lab/e4-mapping` | [`tools.prompt_lab_e4_mapping_save`](../../blueprints/tools.py#L1752) |
| OPTIONS, POST | `/api/prompt-lab/e4/step1` | [`tools.prompt_lab_e4_step1`](../../blueprints/tools.py#L1786) |
| OPTIONS, POST | `/api/prompt-lab/e4/step2` | [`tools.prompt_lab_e4_step2`](../../blueprints/tools.py#L1821) |
| OPTIONS, POST | `/api/prompt-lab/e4/step3` | [`tools.prompt_lab_e4_step3`](../../blueprints/tools.py#L1886) |
| GET, HEAD, OPTIONS | `/api/prompt-lab/evaluation` | [`tools.prompt_lab_evaluation`](../../blueprints/tools.py#L1699) |
| OPTIONS, POST | `/api/prompt-lab/evaluation/download` | [`tools.prompt_lab_evaluation_download`](../../blueprints/tools.py#L1714) |
| OPTIONS, POST | `/api/prompt-lab/iterate` | [`tools.prompt_lab_iterate`](../../blueprints/tools.py#L1563) |
| GET, HEAD, OPTIONS | `/api/prompt-lab/prompt` | [`tools.prompt_lab_get_prompt`](../../blueprints/tools.py#L1692) |
| OPTIONS, POST | `/api/prompt-lab/run` | [`tools.prompt_lab_run`](../../blueprints/tools.py#L1505) |
| OPTIONS, POST | `/api/prompt-lab/save` | [`tools.prompt_lab_save`](../../blueprints/tools.py#L1672) |
| OPTIONS, POST | `/api/prompt-lab/y4-export/json` | [`tools.prompt_lab_y4_export_json`](../../blueprints/tools.py#L1929) |
| GET, HEAD, OPTIONS | `/api/students/<int:student_id>/minutes` | [`tools.api_student_minutes`](../../blueprints/tools.py#L619) |
| OPTIONS, POST | `/api/transcript` | [`tools.api_transcript`](../../blueprints/tools.py#L45) |
| OPTIONS, POST | `/api/transcript/docx` | [`tools.api_transcript_docx`](../../blueprints/tools.py#L531) |
| GET, HEAD, OPTIONS | `/internal` | [`tools.internal_download_page`](../../blueprints/tools.py#L1497) |
| GET, HEAD, OPTIONS | `/prompt-lab` | [`tools.prompt_lab_page`](../../blueprints/tools.py#L1489) |
| GET, HEAD, OPTIONS | `/students/<int:sid>/growth-talk` | [`growth_talk.page_workspace`](../../blueprints/growth_talk.py#L51) |
| GET, HEAD, OPTIONS | `/tools/internal` | [`tools.internal_download_page`](../../blueprints/tools.py#L1497) |
| GET, HEAD, OPTIONS | `/tools/prompt-lab` | [`tools.prompt_lab_page`](../../blueprints/tools.py#L1489) |
| GET, HEAD, OPTIONS | `/tools/transcript` | [`tools.transcript_page`](../../blueprints/tools.py#L37) |
| GET, HEAD, OPTIONS | `/transcript` | [`tools.transcript_page`](../../blueprints/tools.py#L37) |

### Flash 14 First Touch and Copilot

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| DELETE, OPTIONS | `/api/copilot/chats/<chat_id>` | [`copilot.api_delete_chat`](../../blueprints/copilot.py#L1110) |
| GET, HEAD, OPTIONS | `/api/copilot/chats/<chat_id>` | [`copilot.api_get_chat`](../../blueprints/copilot.py#L1097) |
| GET, HEAD, OPTIONS | `/api/first-touch/reports/<int:report_id>/activity-hub.json` | [`copilot.api_report_activity_hub`](../../blueprints/copilot.py#L1232) |
| OPTIONS, POST | `/api/students/<int:sid>/copilot/assistant` | [`copilot.api_student_assistant`](../../blueprints/copilot.py#L1068) |
| GET, HEAD, OPTIONS | `/api/students/<int:sid>/copilot/chats` | [`copilot.api_list_chats`](../../blueprints/copilot.py#L1088) |
| GET, HEAD, OPTIONS | `/api/v2/copilot/jobs/<job_id>` | [`copilot.api_job_status`](../../blueprints/copilot.py#L649) |
| GET, HEAD, OPTIONS | `/api/v2/copilot/sessions/<int:session_id>` | [`copilot.api_get_session`](../../blueprints/copilot.py#L259) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/assistant` | [`copilot.api_session_assistant`](../../blueprints/copilot.py#L1077) |
| OPTIONS, PATCH | `/api/v2/copilot/sessions/<int:session_id>/interest-draft` | [`copilot.api_save_interest_draft`](../../blueprints/copilot.py#L449) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/next-steps` | [`copilot.api_next_steps`](../../blueprints/copilot.py#L570) |
| OPTIONS, PATCH | `/api/v2/copilot/sessions/<int:session_id>/phase` | [`copilot.api_save_phase`](../../blueprints/copilot.py#L334) |
| OPTIONS, PATCH | `/api/v2/copilot/sessions/<int:session_id>/projects` | [`copilot.api_review_projects`](../../blueprints/copilot.py#L615) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/projects` | [`copilot.api_generate_projects`](../../blueprints/copilot.py#L600) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/report-confirm` | [`copilot.api_confirm_report`](../../blueprints/copilot.py#L695) |
| GET, HEAD, OPTIONS | `/api/v2/copilot/sessions/<int:session_id>/report-pdf` | [`copilot.api_report_pdf`](../../blueprints/copilot.py#L736) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/report-prepare` | [`copilot.api_prepare_report`](../../blueprints/copilot.py#L634) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/report-preview` | [`copilot.api_preview_report`](../../blueprints/copilot.py#L667) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/sources` | [`copilot.api_upload_source`](../../blueprints/copilot.py#L492) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/supplement` | [`copilot.api_supplement`](../../blueprints/copilot.py#L555) |
| OPTIONS, POST | `/api/v2/copilot/sessions/<int:session_id>/talking-points` | [`copilot.api_talking_points`](../../blueprints/copilot.py#L585) |
| GET, HEAD, OPTIONS | `/api/v2/students/<int:sid>/copilot/sessions` | [`copilot.api_list_sessions`](../../blueprints/copilot.py#L220) |
| OPTIONS, POST | `/api/v2/students/<int:sid>/copilot/sessions` | [`copilot.api_create_session`](../../blueprints/copilot.py#L236) |
| GET, HEAD, OPTIONS | `/first-touch` | [`copilot.page_home`](../../blueprints/copilot.py#L915) |
| GET, HEAD, OPTIONS | `/first-touch/archive/<int:sid>` | [`copilot.page_archive`](../../blueprints/copilot.py#L960) |
| GET, HEAD, OPTIONS | `/first-touch/copilot` | [`copilot.page_chat_picker`](../../blueprints/copilot.py#L934) |
| GET, HEAD, OPTIONS | `/first-touch/copilot/<int:sid>` | [`copilot.page_chat`](../../blueprints/copilot.py#L940) |
| GET, HEAD, OPTIONS | `/first-touch/guide` | [`copilot.page_guide`](../../blueprints/copilot.py#L950) |
| GET, HEAD, OPTIONS | `/first-touch/students/<int:sid>` | [`copilot.page_workspace`](../../blueprints/copilot.py#L994) |

### Flash 15 M1 preparation

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/m1/jobs/<job_id>` | [`m1.api_job_status`](../../blueprints/m1.py#L1034) |
| GET, HEAD, OPTIONS | `/api/m1/mentors` | [`m1.api_mentors`](../../blueprints/m1.py#L576) |
| GET, HEAD, OPTIONS | `/api/m1/preps` | [`m1.api_preps`](../../blueprints/m1.py#L517) |
| OPTIONS, POST | `/api/m1/preps` | [`m1.api_create_prep`](../../blueprints/m1.py#L592) |
| GET, HEAD, OPTIONS | `/api/m1/preps/<int:prep_id>` | [`m1.api_prep_detail`](../../blueprints/m1.py#L644) |
| OPTIONS, PATCH | `/api/m1/preps/<int:prep_id>` | [`m1.api_update_prep`](../../blueprints/m1.py#L760) |
| OPTIONS, PUT | `/api/m1/preps/<int:prep_id>/doc` | [`m1.api_save_doc`](../../blueprints/m1.py#L876) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/export` | [`m1.api_export`](../../blueprints/m1.py#L987) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/fact-flags/<flag_id>/ack` | [`m1.api_fact_flag_ack`](../../blueprints/m1.py#L946) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/finalize` | [`m1.api_finalize`](../../blueprints/m1.py#L923) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/generate` | [`m1.api_generate`](../../blueprints/m1.py#L1001) |
| GET, HEAD, OPTIONS | `/api/m1/preps/<int:prep_id>/overview` | [`m1.api_prep_overview`](../../blueprints/m1.py#L653) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/reopen` | [`m1.api_reopen`](../../blueprints/m1.py#L972) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/safety-ack` | [`m1.api_safety_ack`](../../blueprints/m1.py#L911) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/sources` | [`m1.api_add_source`](../../blueprints/m1.py#L796) |
| GET, HEAD, OPTIONS | `/api/m1/roster` | [`m1.api_roster`](../../blueprints/m1.py#L554) |
| DELETE, OPTIONS | `/api/m1/sources/<int:source_id>` | [`m1.api_delete_source`](../../blueprints/m1.py#L857) |
| OPTIONS, PATCH | `/api/m1/sources/<int:source_id>` | [`m1.api_update_source`](../../blueprints/m1.py#L831) |
| GET, HEAD, OPTIONS | `/api/m1/students` | [`m1.api_students`](../../blueprints/m1.py#L506) |
| GET, HEAD, OPTIONS | `/api/m1/students/<int:student_id>/overview` | [`m1.api_student_overview`](../../blueprints/m1.py#L1115) |
| GET, HEAD, OPTIONS | `/m1` | [`m1.page_home`](../../blueprints/m1.py#L364) |
| GET, HEAD, OPTIONS | `/m1/assets/<path:filename>` | [`m1.m1_asset`](../../blueprints/m1.py#L44) |
| GET, HEAD, OPTIONS | `/m1/plans` | [`m1.page_plans`](../../blueprints/m1.py#L393) |
| GET, HEAD, OPTIONS | `/m1/preps` | [`m1.page_preps`](../../blueprints/m1.py#L381) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>` | [`m1.page_student`](../../blueprints/m1.py#L399) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>/prep` | [`m1.page_workspace`](../../blueprints/m1.py#L407) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>/print` | [`m1.page_print`](../../blueprints/m1.py#L418) |
| GET, HEAD, OPTIONS | `/m1/reports` | [`m1.page_reports`](../../blueprints/m1.py#L387) |
| GET, HEAD, OPTIONS | `/m1/students/<int:student_id>` | [`m1.page_student_hub`](../../blueprints/m1.py#L1125) |

### Flash 16 M1 session reports

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/m1/preps/<int:prep_id>/report` | [`m1_report.api_report`](../../blueprints/m1_report.py#L292) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/approve` | [`m1_report.api_report_approve`](../../blueprints/m1_report.py#L775) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/confirm-flag` | [`m1_report.api_report_confirm_flag`](../../blueprints/m1_report.py#L710) |
| OPTIONS, PUT | `/api/m1/preps/<int:prep_id>/report/doc` | [`m1_report.api_report_doc`](../../blueprints/m1_report.py#L604) |
| OPTIONS, PUT | `/api/m1/preps/<int:prep_id>/report/evidence/<eid>` | [`m1_report.api_report_evidence`](../../blueprints/m1_report.py#L664) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/generate` | [`m1_report.api_report_generate`](../../blueprints/m1_report.py#L439) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/publish` | [`m1_report.api_report_publish`](../../blueprints/m1_report.py#L809) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/reopen` | [`m1_report.api_report_reopen`](../../blueprints/m1_report.py#L846) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/safety-ack` | [`m1_report.api_report_safety_ack`](../../blueprints/m1_report.py#L755) |
| GET, HEAD, OPTIONS | `/api/m1/preps/<int:prep_id>/report/speakers` | [`m1_report.api_report_speakers`](../../blueprints/m1_report.py#L305) |
| OPTIONS, PUT | `/api/m1/preps/<int:prep_id>/report/speakers` | [`m1_report.api_report_speakers_save`](../../blueprints/m1_report.py#L318) |
| OPTIONS, POST | `/api/m1/preps/<int:prep_id>/report/transcript` | [`m1_report.api_report_transcript`](../../blueprints/m1_report.py#L377) |
| GET, HEAD, OPTIONS | `/api/m1/report-statuses` | [`m1_report.api_report_statuses`](../../blueprints/m1_report.py#L365) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>/report` | [`m1_report.page_report`](../../blueprints/m1_report.py#L209) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>/report/evidence` | [`m1_report.page_report_evidence`](../../blueprints/m1_report.py#L275) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>/report/print` | [`m1_report.page_report_print`](../../blueprints/m1_report.py#L232) |
| GET, HEAD, OPTIONS | `/m1/preps/<int:prep_id>/report/sources` | [`m1_report.page_report_sources`](../../blueprints/m1_report.py#L220) |

### Flash 17 M1 plan authoring and delivery

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| DELETE, OPTIONS | `/api/m1/plan-files/<int:file_id>` | [`m1_plan.api_plan_file_delete`](../../blueprints/m1_plan.py#L438) |
| GET, HEAD, OPTIONS | `/api/m1/plans` | [`m1_plan.api_plans`](../../blueprints/m1_plan.py#L232) |
| OPTIONS, POST | `/api/m1/plans` | [`m1_plan.api_plan_create`](../../blueprints/m1_plan.py#L255) |
| GET, HEAD, OPTIONS | `/api/m1/plans/<int:plan_id>` | [`m1_plan.api_plan_detail`](../../blueprints/m1_plan.py#L302) |
| OPTIONS, PATCH | `/api/m1/plans/<int:plan_id>` | [`m1_plan.api_plan_header`](../../blueprints/m1_plan.py#L310) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/activity-proposals` | [`m1_plan.api_activity_proposal_create`](../../blueprints/m1_plan.py#L1331) |
| GET, HEAD, OPTIONS | `/api/m1/plans/<int:plan_id>/activity-proposals/<proposal_id>` | [`m1_plan.api_activity_proposal_get`](../../blueprints/m1_plan.py#L1353) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/activity-proposals/<proposal_id>/accept` | [`m1_plan.api_activity_proposal_accept`](../../blueprints/m1_plan.py#L1365) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/activity-proposals/<proposal_id>/cancel` | [`m1_plan.api_activity_proposal_cancel`](../../blueprints/m1_plan.py#L1381) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/approve` | [`m1_plan.api_plan_approve`](../../blueprints/m1_plan.py#L497) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/brief` | [`m1_plan.api_plan_context_save`](../../blueprints/m1_plan.py#L1292) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/brief/confirm` | [`m1_plan.api_plan_context_save`](../../blueprints/m1_plan.py#L1292) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/brief/extract` | [`m1_plan.api_plan_extract_inputs`](../../blueprints/m1_plan.py#L1317) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/durations` | [`m1_plan.api_plan_context_save`](../../blueprints/m1_plan.py#L1292) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/extract-inputs` | [`m1_plan.api_plan_extract_inputs`](../../blueprints/m1_plan.py#L1317) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/files` | [`m1_plan.api_plan_file_upload`](../../blueprints/m1_plan.py#L405) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/generate` | [`m1_plan.api_plan_generate`](../../blueprints/m1_plan.py#L703) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/goals` | [`m1_plan.api_plan_goals`](../../blueprints/m1_plan.py#L337) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/goals/<code>/fill` | [`m1_plan.api_plan_goal_fill`](../../blueprints/m1_plan.py#L682) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/inputs` | [`m1_plan.api_plan_inputs`](../../blueprints/m1_plan.py#L352) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/internal` | [`m1_plan.api_plan_internal_save`](../../blueprints/m1_plan.py#L468) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/parent` | [`m1_plan.api_plan_parent_save`](../../blueprints/m1_plan.py#L539) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/parent/confirm` | [`m1_plan.api_plan_parent_confirm`](../../blueprints/m1_plan.py#L570) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/parent/export` | [`m1_plan.api_plan_parent_export`](../../blueprints/m1_plan.py#L593) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/parent/generate` | [`m1_plan.api_plan_parent_generate`](../../blueprints/m1_plan.py#L738) |
| OPTIONS, PUT | `/api/m1/plans/<int:plan_id>/personal` | [`m1_plan.api_plan_personal`](../../blueprints/m1_plan.py#L371) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/personal/summary` | [`m1_plan.api_plan_personal_summary`](../../blueprints/m1_plan.py#L692) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/read-report` | [`m1_plan.api_plan_read_report`](../../blueprints/m1_plan.py#L674) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/regenerate` | [`m1_plan.api_plan_regenerate`](../../blueprints/m1_plan.py#L722) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/reopen` | [`m1_plan.api_plan_reopen`](../../blueprints/m1_plan.py#L517) |
| GET, HEAD, OPTIONS | `/api/m1/plans/<int:plan_id>/versions` | [`m1_plan.api_plan_versions`](../../blueprints/m1_plan.py#L622) |
| GET, HEAD, OPTIONS | `/api/m1/plans/eligible` | [`m1_plan.api_plans_eligible`](../../blueprints/m1_plan.py#L249) |
| GET, HEAD, OPTIONS | `/m1/plans/<int:plan_id>` | [`m1_plan.page_plan`](../../blueprints/m1_plan.py#L1104) |
| GET, HEAD, OPTIONS | `/m1/plans/<int:plan_id>/parent/print` | [`m1_plan.page_plan_parent_print`](../../blueprints/m1_plan.py#L1248) |
| GET, HEAD, OPTIONS | `/m1/plans/<int:plan_id>/print` | [`m1_plan.page_plan_print`](../../blueprints/m1_plan.py#L1235) |
| GET, HEAD, OPTIONS | `/m1/plans/<int:plan_id>/sessions/<int:session_no>/print` | [`m1_plan.page_plan_session_print`](../../blueprints/m1_plan.py#L1172) |

### Flash 18 M1 plan collaboration and teams

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/api/m1/plans/<int:plan_id>/collaboration` | [`m1_plan.api_plan_collaboration`](../../blueprints/m1_plan.py#L1396) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/leases/acquire` | [`m1_plan.api_plan_lease_acquire`](../../blueprints/m1_plan.py#L1426) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/leases/release` | [`m1_plan.api_plan_lease_release`](../../blueprints/m1_plan.py#L1450) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/leases/renew` | [`m1_plan.api_plan_lease_renew`](../../blueprints/m1_plan.py#L1438) |
| OPTIONS, POST | `/api/m1/plans/<int:plan_id>/leases/takeover` | [`m1_plan.api_plan_lease_takeover`](../../blueprints/m1_plan.py#L1462) |
| GET, HEAD, OPTIONS, POST | `/api/m1/plans/<int:plan_id>/presence` | [`m1_plan.api_plan_presence`](../../blueprints/m1_plan.py#L1407) |
| OPTIONS, PATCH | `/api/m1/plans/<int:plan_id>/sections/<section>` | [`m1_plan.api_plan_section_patch`](../../blueprints/m1_plan.py#L1476) |
| GET, HEAD, OPTIONS | `/api/m1/students/<int:student_id>/team` | [`m1_plan.api_student_team`](../../blueprints/m1_plan.py#L1515) |
| OPTIONS, POST | `/api/m1/students/<int:student_id>/team` | [`m1_plan.api_student_team_add`](../../blueprints/m1_plan.py#L1524) |
| DELETE, OPTIONS | `/api/m1/students/<int:student_id>/team/<int:user_id>` | [`m1_plan.api_student_team_remove`](../../blueprints/m1_plan.py#L1536) |

### Flash 19 External API and partner integrations

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| OPTIONS, POST | `/api/internal/partners/v1/y4/reservations/<reservation_id>/releases` | [`partner_results.approve_release`](../../blueprints/partner_results.py#L44) |
| DELETE, OPTIONS | `/api/internal/partners/v1/y4/reservations/<reservation_id>/releases/<version>` | [`partner_results.withdraw_release`](../../blueprints/partner_results.py#L61) |
| GET, HEAD, OPTIONS | `/api/partners/v1/y4/availability` | [`partner_reservations.get_availability`](../../blueprints/partner_reservations.py#L83) |
| OPTIONS, POST | `/api/partners/v1/y4/reservations` | [`partner_reservations.create_reservation`](../../blueprints/partner_reservations.py#L99) |
| GET, HEAD, OPTIONS | `/api/partners/v1/y4/reservations/<reservation_id>` | [`partner_reservations.get_reservation`](../../blueprints/partner_reservations.py#L112) |
| GET, HEAD, OPTIONS | `/api/partners/v1/y4/reservations/<reservation_id>/results/<version>` | [`partner_results.result`](../../blueprints/partner_results.py#L32) |
| OPTIONS | `/api/v1/<path:_any>` | [`api_v1._v1_options`](../../blueprints/api_v1.py#L80) |
| GET, HEAD, OPTIONS | `/api/v1/growth-talk-reports/<int:report_id>` | [`api_v1.v1_growth_talk_report`](../../blueprints/api_v1.py#L150) |
| GET, HEAD, OPTIONS | `/api/v1/health` | [`api_v1.v1_health`](../../blueprints/api_v1.py#L86) |
| GET, HEAD, OPTIONS | `/api/v1/reports/<int:report_id>` | [`api_v1.v1_report_meta`](../../blueprints/api_v1.py#L167) |
| GET, HEAD, OPTIONS | `/api/v1/reports/<int:report_id>/e4-protocol` | [`api_v1.v1_report_e4_protocol`](../../blueprints/api_v1.py#L259) |
| GET, HEAD, OPTIONS | `/api/v1/reports/<int:report_id>/pdf` | [`api_v1.v1_report_pdf`](../../blueprints/api_v1.py#L232) |
| GET, HEAD, OPTIONS | `/api/v1/reports/<int:report_id>/y4-json` | [`api_v1.v1_report_y4_json`](../../blueprints/api_v1.py#L188) |
| GET, HEAD, OPTIONS | `/api/v1/reports/<int:report_id>/y4-md` | [`api_v1.v1_report_y4_md`](../../blueprints/api_v1.py#L206) |
| GET, HEAD, OPTIONS | `/api/v1/students` | [`api_v1.v1_students`](../../blueprints/api_v1.py#L96) |
| GET, HEAD, OPTIONS | `/api/v1/students/<int:student_id>/growth-talk-reports` | [`api_v1.v1_student_growth_talk_reports`](../../blueprints/api_v1.py#L131) |
| GET, HEAD, OPTIONS | `/api/v1/students/<int:student_id>/reports` | [`api_v1.v1_student_reports`](../../blueprints/api_v1.py#L111) |

### Flash 20 Application entry points, assets and deployment

| Methods | Route | Flask endpoint |
| --- | --- | --- |
| GET, HEAD, OPTIONS | `/` | [`landing`](../../app.py#L198) |
| GET, HEAD, OPTIONS | `/admin_v2.css` | [`serve_admin_v2_css`](../../app.py#L134) |
| GET, HEAD, OPTIONS | `/api/app/boot` | [`app_shell.api_app_boot`](../../blueprints/app_shell.py#L38) |
| GET, HEAD, OPTIONS | `/app/` | [`app_shell.app_page`](../../blueprints/app_shell.py#L24) |
| GET, HEAD, OPTIONS | `/app/<path:rest>` | [`app_shell.app_page`](../../blueprints/app_shell.py#L24) |
| GET, HEAD, OPTIONS | `/app/assets/<path:filename>` | [`app_shell.app_assets`](../../blueprints/app_shell.py#L18) |
| GET, HEAD, OPTIONS | `/branding/<path:filename>` | [`branding`](../../app.py#L163) |
| GET, HEAD, OPTIONS | `/command-palette.js` | [`serve_command_palette_js`](../../app.py#L139) |
| GET, HEAD, OPTIONS | `/css/six_am.css` | [`serve_six_am_css`](../../app.py#L145) |
| GET, HEAD, OPTIONS | `/favicon.ico` | [`favicon`](../../app.py#L157) |
| GET, HEAD, OPTIONS | `/js/six_am/<path:filename>` | [`serve_six_am_module_js`](../../app.py#L151) |
| GET, HEAD, OPTIONS | `/static/<any('client.css','student.css','booking.css','booking-landscape.png','journal-landscape.png'):filename>` | [`client_asset`](../../app.py#L125) |
| GET, HEAD, OPTIONS | `/student/assets/alpine-3.14.9.min.js` | [`questionnaires.alpine_asset`](../../blueprints/questionnaires.py#L658) |
| GET, HEAD, OPTIONS | `/style.css` | [`serve_style`](../../app.py#L129) |
