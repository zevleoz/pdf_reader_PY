# Family Institute desktop implementation plan

Use the branch `review/family-institute-staff` in PDF_converter. The review artifact is `output/family-institute-staff-review.html` in the parent workspace. Its screenshots show the release baseline. The updated desktop shell, case navigation and Shanghai behavior are implemented in the review branch. Start each work order from that branch’s current head.

## Which screens warrant work

“Active” below means a normal staff navigation item or an action inside a current case reaches the screen. This is repository evidence. Production visit counts were unavailable.

| Status | Desktop surfaces | Evidence and disposition |
|---|---|---|
| Current staff workflows | Login, platform picker, workbench, availability, students, booking, front-desk handoff, all seven 360 tabs, questionnaires, bank, minutes, three First Touch phases, users and personal settings | Staff React routes, role-filtered rail and case actions. Apply the approved review findings here. |
| Active server-rendered workflows | First Touch roster, guide and admin archive, report generator, dashboard, Y4 signals, internal exports, Prompt Lab | Rail links and meeting tools open these routes. They inherit the updated staff shell. Refine the contents with the work orders below. |
| Linked compatibility workflows | Earlier workbench, roster, case file, bank, user editor, meeting workspace and minutes editor | Current screens expose explicit legacy links; the old roster links to the case and minutes. The generator also opens the earlier minutes page. Maintain their shared layout. Move callers to the current equivalent after verifying feature and parameter parity. |
| Conditional specialist view | Public API documentation | Admin navigation opens documentation for an external integration audience. Preserve deep links; prioritize quick start and endpoint discovery separately from internal navigation. |
| Defer | Earlier booking administration, standalone 6AM overview/student/rules and developer component kit | The current booking rail opens `/app/booking`; the kit has no ordinary staff entry. The React rail intentionally omits standalone 6AM; the current case 6AM tab remains active. Historic links can still open these pages. Reopen dedicated redesign work if an owner identifies an active task or access logs establish use. |
| Outside this release | Family and student portals, M1, PDF document design | Desktop Family Institute staff workflows are the scope. |

The office policy is organization-wide Shanghai first. The staff calendar opens on active Shanghai. For staff-account office edits, Shanghai takes precedence among explicitly authorized offices. A Beijing-only or Shenzhen-only assignment retains its own office. Existing accounts change only on an explicit office edit. Keep the distinction between office capacity, individual assessor availability and access authorization.

## Work orders

Each order below can be pasted into a Flash agent chat with the branch and this document. Return a scoped diff, the path through the UI used for verification, and desktop before/after captures with synthetic records. The integrator owns the tracked Vite bundle so independent agents can work on source files without conflicting generated assets.

### A. Booking, roster and responsibility

Own `frontend/src/pages/{Workbench,Students,Handoff}.tsx`, `workbench/`, `booking/` and `profile/ScheduleTab.tsx`. Start with the integrated fixes for scope labels, credential isolation and booking-specific links. Finish the review’s actionable roster next steps, clear office/date feedback when changing weeks, and explicit range-edit intent for assessor availability.

Exercise an administrator with no bound advisor, a named advisor, a read-only user and a front-desk account. Follow two appointments for the same student, switch offices rapidly and retry an unavailable slot. Verify that the selected booking, candidate list, credential copy and return destination all agree. Use the role’s actual accessible offices for availability. A successful booking and a recorded visit are distinct events.

### B. Report generation, minutes and delivery

Own `templates/index.html`, `frontend/src/pages/Minutes.tsx`, `minutes/`, `profile/{OverviewTab,Y4Tab,ReportFilesTab}.tsx` and the minutes links in the old roster and case templates. Put the destination student and report round above the generator inputs. Distinguish a case-linked record from a standalone draft before transcription. Preserve the existing non-case path.

Inventory legacy parameters `student_id`, `report_id`, `name`, `grade` and the `#m<ID>` history anchor. Verify the new editor restores the intended record and saved draft before replacing each caller. Test same-name students, a student with two report rounds, an unlinked draft and a restricted viewer. Verify that preview/download retrieves the selected existing artifact. Keep the current manual signing check beside external delivery. Changes to official Y4 output or its version selection need separate product review.

### C. First Touch desktop meeting

Own `frontend/src/pages/first-touch/`, `profile/FirstTouchTab.tsx` and `templates/first_touch/`. The roster already routes eligible cases into the current meeting and blocked cases into that student's Y4 materials. Keep a case breadcrumb and the secondary tools menu. Show the selected interest above the scoring grid. Distinguish a visited phase from a fulfilled confirmation requirement. Link missing items in the confirmation panel to the actual editor or score.

Walk one case through preparation, live scoring, save/reload, missing requirements, confirmation and archive. Compare report versions and check that canceled edits do not become confirmed work. Keep the earlier workspace reachable until both workflows support the operations its users rely on.

### D. Staff insights and internal tools

Own `templates/{dashboard,y4_signals,internal,prompt_lab}.html`. Reuse the desktop shell. For dashboard and signals, show cohort scope or student plus source round at the top. Give a failed data request a local retry. Test the dashboard with populated data and chart loading enabled. Distinguish unavailable charts from an empty cohort. For exports, show the selected student and source date beside the action. For Prompt Lab, distinguish saving feedback from generating a candidate version.

Check the admin, advisor and viewer entry points that their permissions allow. Use two reports for one synthetic student. Verify range or student changes cannot leave previous results active. A missing chart script should leave a useful status. Place standalone 6AM redesign in the deferred queue; case-level 6AM remains in E.

### E. Case questionnaires, 6AM and entry copy

Own `frontend/src/pages/{Questionnaires,QuestionnaireBank,Settings}.tsx`, `profile/{QuestionnaireTab,SixAmTab}.tsx` and staff login/platform templates. Add a route out of an empty task tab when another status contains work. Put distribution history and response status together. Name the 6AM artifact and identify which Y4 round generation will use. Give common operations specific labels in Chinese. Keep public integration docs changes limited to quick-start ordering and existing anchors.

Check a bank item that is disabled with an already-issued assignment, an empty pending queue with sent tasks, a missing Y4 source and an eligible case. A read-only account can inspect permitted content; mutating actions must follow existing backend rules.

### F. Account office policy and compatibility validation

Own `frontend/src/pages/{Users.tsx,users/}` and `frontend/src/lib/offices.ts`. Verify the integrated Shanghai preference using reversed selection order, Shanghai being removed, Shanghai being inactive, an account with one non-Shanghai office and an existing multi-office assessor. Show the effective primary before save and on the saved row. Check which future appointments need reassignment when access changes. Review the old user editor against the current editor by role before changing any fallback link.

For the remaining compatibility links, record their direct caller, parameters, distinct capability and current equivalent. Update a live caller only when a fixture walkthrough reaches the same outcome. Leave bookmarked routes available. Unused and unverified pages receive no standalone redesign work.

## Integration and release evidence

1. Merge source changes in work-order-sized diffs. Rebuild once from `frontend/` with `npm run build`. Include the tracked `static/app` output.
2. Run the related pytest modules from the repository root with its temporary database configuration. Include First Touch, office permissions, workbench, booking handoff and profile routes. Run the existing minutes migration checks for work order B.
3. At 1440 × 940 and a narrower desktop width, open a current React page, enter a server-rendered destination, search for a student and return to the same case. Verify rail navigation, keyboard search, readable forms, tables, loading and empty states.
4. Validate the three distinct staff access scopes with synthetic records. Include screenshots of Shanghai and a single-office exception. Record the originating task for any proposed compatibility route retirement. Deliver the branch for release review.
