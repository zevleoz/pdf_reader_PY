# Family-facing pages on the profiling site

## Share links

| Audience | Link | Use |
| --- | --- | --- |
| Any family | `https://report.p4learning-ark.app/booking` | Reusable booking page with the current active centers and their available times. |
| Family invited by staff | Copy the link generated in the staff booking screen | The returned `/booking?invite=…&loc=…` identifies the office and source. Keep the complete URL. Each invite can create one booking. |
| Student with an account | `https://report.p4learning-ark.app/student/login` | Use with credentials issued through the staff handoff. The home page shows that student's assigned questionnaires. |
| Student sent one questionnaire | Copy the generated `/q/<token>` URL from the profiling site | Opens the individual assignment. The backend checks its expiry and marks the token used after submission. |

The host is configured in `nginx_y4.conf`. Staff booking and account handoffs use the current browser origin. Questionnaire distribution uses the proxied request origin, so staging and local tests get their own links. These pages run in the same Flask application and use the same profiling database. The review HTML is a design fixture.

## Agent work orders

Run the following from the profiling release checkout. Default to Flash or the least expensive available coding model for each bounded task. A coordinator can run these independently after agreeing on the shared CSS classes. Reserve a stronger model for a failing integration or a question about changing booking or access rules. Give each agent its file list, the relevant route contract, and the acceptance checks below.

| Owner | Work order | Evidence to return |
| --- | --- | --- |
| Flash A · Booking | Edit `templates/booking.html` and `static/booking.css`. Load active centers from `/api/locations`, office dates from `/api/availability/month`, and times from `/api/availability`. Post the selected office, local start time and student details to `/api/booking`. Preserve signed invite attribution, consent and handling of a slot taken during booking. | Desktop and phone screenshots. Create one fixture reservation through the form and verify the office, appointment, optional fields and student ID in the database. Open a staff invite and verify its receipt and single-use behavior. |
| Flash B · Student | Edit `templates/student/` and `static/student.css`. Use the existing credential, assignment, draft and submit routes in `blueprints/questionnaires.py`. Keep both account and token modes, resume, final validation and keyboard operation. Only show success after the server acknowledges submission. | Sign in, save, reload, submit and confirm a raw response on the same assignment. Repeat using a one-time link in a fresh browser session. Check the used-link message and account logout. |
| Flash C · Links and assets | Check `frontend/src/pages/booking/{Panels,HandoffPanel}.tsx`, questionnaire distribution, narrow asset routes in `app.py`, and `static/client.css`. Use real URLs returned by the backend. | For generic booking, office invite, account login and questionnaire token, report destination and whether staff or student login is expected. Confirm anonymous GETs return the correct asset MIME types. |
| Integrator · Acceptance | Combine the three outputs, run the focused tests, then use a browser against a fresh temporary SQLite database. | Test totals, failed steps if any, and any differences between local verification and the deployed site. |

The [Flash interface audit plan](interface-audit-flash-plan.md) builds on this acceptance pass. Its [route inventory](interface-audit-inventory.md) assigns every registered release interface to a work order. The booking disclosure is titled **用户安全手册** and currently has placeholder body copy.

## Verification

Use the repo's pytest configuration, which selects an isolated database by default. For a standalone local server, set `DATABASE_URL` to a fresh temporary SQLite path **before importing the Flask app**. Use synthetic student records throughout.

```sh
python -m pytest -q test_s5_booking.py test_s5_booking_handoff.py test_task_h_offices.py test_student_questionnaire_ui.py test_questionnaire_scoring.py
```

Check a 393-pixel phone viewport and a desktop viewport. Compare against the approved family prototype in the workspace audit directory. Keep center labels free of street addresses, all time buttons equal in size, and the two-hour duration visible. Check login, confirmation and completion as open page layouts. Verify focus, reduced motion and readable errors. A production rollout is a separate release step. Recheck the public URLs after that release.
