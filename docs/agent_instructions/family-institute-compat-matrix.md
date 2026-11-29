# Compatibility link inventory (work order F)

Baseline walkthrough, 2026-11-29. Branch `flash-f/office-policy` from `review/family-institute-staff` @ 69c02d5.
Fixture: temporary SQLite database, synthetic accounts only (`f_admin`, `f_multi`, `f_bj`, `f_front`, `f_viewer`, `f_m1admin`) and two synthetic students (`Y4-0001`, `Y4-0002`). No production data, no deployment.

Every route below returned 200 as an administrator except `/kit`, which has no server route (the component kit exists only at `/app/kit`). Bookmarked legacy URLs stay reachable; no route was removed.

| Legacy entry | Route (definition) | Caller at baseline | Parameters | Capability the legacy page still carries | Current equivalent | Disposition |
|---|---|---|---|---|---|---|
| Earlier workbench | `/workspace` (`blueprints/workspace.py:35`) | `frontend/src/pages/Workbench.tsx:197`「旧版工作台」, `frontend/src/pages/Questionnaires.tsx:412`「旧版工作台」 | none | Server-rendered stage counters and questionnaire switches per case | `/app/workbench` | Work order A added roster next steps. Keep the explicit legacy access for the task ledger. |
| Earlier roster | `/students` (`blueprints/students.py:34`) | `frontend/src/pages/Students.tsx:275`「旧版学生档案」 | none | Report rows, minutes links (`report_id`, `#m<ID>`) and exports in one table | `/app/students` | Keep. The roster table is the only list that opens minutes with a report round preselected. |
| Earlier case file | `/students/<code>` (`blueprints/students.py:417`) | `templates/students.html:426`, `:481` (roster row and quick action) | path `code` | Old report layout, minutes drafting and export from the case | `/app/students/<code>` | Keep deep links. Caller migration belongs with the roster decision above. |
| Earlier question bank | `/questionnaires/bank` (`blueprints/questionnaires.py:93`) | `frontend/src/pages/QuestionnaireBank.tsx:182`「旧版题库」 | none | Assignment history rendering in the old table | `/app/questionnaire-bank` | Keep. Work order E owns content parity. |
| Old user editor | `/system/users` (`blueprints/system.py:37`) | `frontend/src/pages/Users.tsx:317`「旧版用户管理」 | none | Limited M1-manager table showed both 心有灵析 and 心有灵析管理 | `/app/users` | Parity restored on the current page this round (limited table now edits 心有灵析管理). Old editor is otherwise a subset: no office, assessor or front-desk creation. Route and link kept; removing the link is a product call. |
| Old settings | `/system/settings` (`blueprints/system.py:45`) | admin nav (`app_utils.ADMIN_NAV` `system.settings`) | none | none, redirects | `/app/settings` | Already converged. |
| Earlier First Touch meeting | `/first-touch/students/<sid>` (`blueprints/copilot.py:994`) | `frontend/src/pages/first-touch/FirstTouch.tsx:25`「原版会谈」, `frontend/src/pages/profile/FirstTouchTab.tsx:52` | path `sid` | Transcript upload and analysis, project suggestions | `/app/first-touch/students/<sid>` | Both workspaces stay reachable until work order C confirms the operations users rely on. |
| Earlier minutes editor | `/tools/transcript`, `/transcript` (`blueprints/tools.py:37`) | `templates/students.html:551`, `:555`, `:611`, `:839`, `:915`; generator `templates/index.html:1590` | `student_id`, `report_id`, `#m<ID>`, plus `name` and `grade` from the generator | Drafting a meeting record for a name and grade with no case or report link | `/app/minutes` (`student_id`, `report_id`, `#m<ID>`) | Work order B moved the roster, case and generator callers to the current editor. Bookmarked legacy URLs remain available. |
| Standalone 6AM | `/insights/six-am` (`blueprints/insights.py:286`) | none (hidden from the React rail, `frontend/src/shell/railModel.ts:38`) | none | Cohort view independent of a case | Case 6AM tab, `/api/reports/<id>/six-am` | Deferred by the plan; deep links stay. |
| Earlier booking administration | `/admin/bookings` (`blueprints/tools.py:954`) | none (rail opens `/app/booking`) | `loc`, `date` | Old booking table and bulk availability screens | `/app/booking` | Deferred; deep links stay. |
| Component kit | no server route (`/kit` 404) | none | none | none | `/app/kit` | Developer-only. No work. |

## Notes

- The React minutes page reads `student_id`, `report_id` and the `#m<ID>` anchor (`frontend/src/pages/Minutes.tsx:41-42`, `:148`). After integration it also reads `name` and `grade` for standalone drafts. The generator now opens the current editor.
- The old roster builds minutes links with the selected report round, which is why migrating `Students.tsx` alone would lose that context.
- Legacy pages inherit the current staff shell; none of them received standalone redesign work this round.
