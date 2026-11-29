# Flash integration handoff

The release candidate combines the current staff build at `7729ce1`, the redesigned family booking and student questionnaire pages, and the available Flash 01–20 deliverables. Reports describe the checkouts they were run on. Use the [current route inventory](interface-audit-inventory.md) to find integrated handlers.

## Integrated changes

| Work | Integration |
| --- | --- |
| Family release and Flash 01–05 | Kept the redesigned booking and questionnaire screens, family assets, synthetic workflow coverage and the **用户安全手册** placeholder. Added regression coverage for both questionnaire draft modes. |
| Flash 06–08 | Integrated assignment ID validation, questionnaire bank and rule validation, staff account deletion safeguards and response handling, M1 account flag validation, and the current staff login redirect guard. |
| Flash 09–16 and 19–20 | Collected the available audit reports, fixtures and regression tests. The report findings remain visible for triage. |
| Flash 17–18 | Integrated the plan upload error response fix and the current M1 presence and team API consistency fixes, with their regression tests. |

Local browser integration reproduced a draft autosave racing with questionnaire submission. Draft saves and submit/delete now serialize on the assignment in the database. Both student draft endpoints require a JSON answers object. A late draft cannot recreate a draft after submission, and an invalid payload leaves the saved answers intact.

The family templates declare their own icon using the existing branding asset. The shared favicon handler retains its baseline behavior. The current staff login template is an active entry point for `/app/`.

## Integrated verification

- Flask matched all **326 route rules and 329 application method bindings**. The staff route map continues to include 15 client routes.
- `npm --prefix frontend run build` succeeded and reproduced the tracked staff bundle. The minutes migration and DP12 revision bridge checks passed.
- Local Chrome with fresh SQLite and synthetic records opened the current staff booking, handoff, questionnaire list, bank and workbench. Desktop and 393 px family flows covered generic booking, pinned staff invites, stale slots, receipts, student login, draft recovery, submission retries, account and token submissions, logout, used and expired links, and anonymous asset MIME types. The final browser run recorded no HTTP 5xx responses.
- Across the 84 pytest modules, the isolated runs and targeted reruns account for **1,421 passed and 7 expected failures**, with no unexpected failures left. The targeted runs used the integrated Git checkout, approved questionnaire seeds from the main checkout, and Chrome access for browser and PDF tests. The staff login and platform tests now assert the current interface. The seven expected failures remain tracked in the Flash 09 and 19 reports.

## Items for release review

- **Current report downloads and round selection.** Flash 10 and 11 reproduce a PDF marked available in the current student profile that returns 404 for some existing records. Confirm which report round the current profile and report files should share. [Flash 10](interface-audit-flash-10-report.md) · [Flash 11](interface-audit-flash-11-report.md)
- **M1 preparation fact flags.** Flash 15 reports that the first autosave can drop flags and that an acknowledgment can fail on a freshly generated draft. Its normal-workflow reproduction remains open. [Flash 15](interface-audit-flash-15-report.md)
- **6AM profile scope.** Flash 12 reports that the review and JSON export routes do not consistently bind the selected profile to the requested report. Verify report and advisor scope before clearing those routes for release. [Flash 12](interface-audit-flash-12-report.md)
- **Scope and account policies.** Review current caller findings on summary account access, booking office scope, and cross-record consistency before release. Treat findings confined to legacy-only routes as compatibility decisions. [Flash 02](interface-audit-flash-02-report.md) · [Flash 10](interface-audit-flash-10-report.md) · [Flash 13](interface-audit-flash-13-report.md)
- Run the integrated staging journeys through Nginx/Gunicorn, verify the candidate revision and public asset delivery, and confirm the target database has the approved questionnaire seeds. Staging and production rollout remain separate from this local integration.
