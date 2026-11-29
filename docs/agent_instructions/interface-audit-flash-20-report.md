# Profiling release interface audit · Flash 20 report

**Work order:** Application entry points, assets and deployment (14 Flask rules · 14 method bindings · 3 staff SPA paths).

**Candidate:** `profiling-stage6-release` worktree at HEAD `048565c` plus the uncommitted family changes (`app.py` asset/favicon handling, five new `static/` family assets, family templates). Route map regenerated from the candidate with a fresh SQLite database: **326 rules / 326 method bindings**, an exact match with the [interface inventory](interface-audit-inventory.md) (no missing rules, no extra rules, no method drift). Staff SPA paths declared in [App.tsx](../../frontend/src/App.tsx#L44-L68) match the inventory's browser-route table.

**Environment:** macOS, Python 3.10.11, Flask 3.1.3, Node 24.16.0, npm 11.13.0, Playwright Chromium 1223. Local server on `127.0.0.1:5057` with a temporary SQLite fixture (`f20admin` admin, `f20view` viewer, no real student data). Production probes were anonymous `curl` only, through the machine's egress proxy.

**Baseline:** `python -m pytest -q test_app_shell.py test_login_platforms.py test_guard_hardening.py` → **87 passed** (rc=0). Supplemental: `tests/first_touch/test_shared_factory.py test_ft_v3_workspace.py test_no_secrets.py` → **17 passed**.

**Build:** `npm run build` in `frontend/` succeeds; emits `static/app/assets/index-Bt6-yKpp.js` (582 kB), `index-r7BY33r1.css` (71 kB) and 18 Archivo font files, byte-identical to the committed `static/app` artifacts (`git status` clean, `index.html` unchanged). The `emptyOutDir` rebuild keeps `first_touch_workspace-eed98b0dcce207b8.js`, which is served from the `frontend/public/assets` symlink but hardcoded in [workspace.html](../../templates/first_touch/workspace.html#L718) and [useWorkspace.ts](../../frontend/src/pages/first-touch/useWorkspace.ts#L10).

## Route and method results

| # | Route | Methods | Caller | Expected role | Contract exercised | Evidence | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `/` | GET, HEAD, OPTIONS | Browsers landing on the host | none | anonymous → 302 `/login`; signed-in → 302 `/platforms`; POST → 405 | `app.py#L200`; test client both sessions | pass |
| 2 | `/admin_v2.css` | GET, HEAD, OPTIONS | v2 shell pages | none | 200 `text/css`, `Cache-Control: no-cache`, ETag | direct request | pass |
| 3 | `/api/app/boot` | GET, HEAD, OPTIONS | SPA boot in [app_shell.py](../../blueprints/app_shell.py#L38-L58) | any signed-in staff | anonymous 401 `{"ok": false}`; admin 200 with `ok/user/policy/nav/platforms` (2 cards, 8 nav groups); viewer 200, 1 card; POST 405 | test client, browser | pass |
| 4 | `/app/` | GET, HEAD, OPTIONS | Staff SPA entry | any signed-in staff | anonymous 302 `/login?next=/app/`; admin 200 index with `name="csrf-token"` meta, boot marker replaced, `Cache-Control: no-store`; `/app` → 308 `/app/`; POST 405 | test client, browser (`/app/` mounted, `/api/app/boot` 200, no console errors) | pass |
| 5 | `/app/<path:rest>` | GET, HEAD, OPTIONS | Staff deep links | any signed-in staff | 14 paths 200 and client-side rendered (`/app/kit`, `/app/students`, `/app/students/STU-1`, `/app/booking`, `/app/handoff`, `/app/questionnaires`, `/app/questionnaire-bank`, `/app/users`, `/app/settings`, `/app/flow`, `/app/workbench`, `/app/minutes`, `/app/first-touch/students/1`, unknown path → NotFound screen) | Playwright navigation with titles captured per path | pass |
| 6 | `/app/assets/<path:filename>` | GET, HEAD, OPTIONS | `index.html` script/link tags, fonts from CSS | none | hashed JS/CSS/font 200 with `text/javascript`, `text/css`, `font/woff2`; `Cache-Control: public, max-age=31536000`; unknown name 404; `../index.html` 404; POST 405 | test client plus browser network log (no 4xx) | pass |
| 7 | `/branding/<path:filename>` | GET, HEAD, OPTIONS | Topbar logo and login brand image | none | `logo_inline.png` 200 `image/png`; `logo_color.png` 200; missing file 404; `../app.py` 404 | direct request | pass |
| 8 | `/command-palette.js` | GET, HEAD, OPTIONS | Shared layout ⌘K script | none | 200 `text/javascript` | direct request | pass |
| 9 | `/css/six_am.css` | GET, HEAD, OPTIONS | 6AM pages | none | 200 `text/css`; conditional GET 304 | direct request | pass |
| 10 | `/favicon.ico` | GET, HEAD, OPTIONS | Browsers | none | 200 `image/png` from the branding fallback (`static/favicon.png` absent) | direct request | pass locally / **fail on production** (see F20-01) |
| 11 | `/js/six_am/<path:filename>` | GET, HEAD, OPTIONS | 6AM module pages | none | `common.js` 200 `text/javascript`; missing module 404 HTML error page | direct request | pass |
| 12 | `/static/<any(...)>` | GET, HEAD, OPTIONS | Family pages ([booking.html](../../templates/booking.html#L7-L8), [student/base.html](../../templates/student/base.html#L28-L29)) | none | `client.css`, `student.css`, `booking.css` 200 `text/css`; `booking-landscape.png`, `journal-landscape.png` 200 `image/png`; HEAD parity; ETag 304; range request 206; unlisted name 404; POST 405 | test client plus browser stylesheet parse (231/29 rules) | pass locally / **fail on production** (see F20-01) |
| 13 | `/student/assets/alpine-3.14.9.min.js` | GET, HEAD, OPTIONS | Student questionnaire pages | none | 200 `text/javascript`, `Cache-Control: public, max-age=31536000` | direct request | pass |
| 14 | `/style.css` | GET, HEAD, OPTIONS | Legacy pages | none | 200 `text/css` | direct request | pass |

Additional runtime checks: production-mode configuration fails fast without `SECRET_KEY` (`RuntimeError`, rc=1) and sets `Secure/HttpOnly/SameSite=Lax` cookies when a key is present; `ProxyFix` turns `X-Forwarded-Proto: https` into a 308 to `https://report.p4learning-ark.app/app/`; `/booking` at 1440 px and 393 px parses `client.css` + `booking.css`, paints the family paper background, has no horizontal overflow and still shows the **用户安全手册** disclosure; `/student/login` parses `client.css` + `student.css`.

## Findings

**F20-01 · fail (pre-deploy, release dependency).** The current production deployment returns **404** for `/static/client.css`, `/static/student.css`, `/static/booking.css` and `/favicon.ico`; `/branding/logo_inline.png`, `/student/assets/alpine-3.14.9.min.js`, `/booking` and the `/app/` login redirect answer 200/302. `cf-cache-status: BYPASS`, so those 404s are not edge-cached and will resolve as soon as the revision ships. The candidate fix is uncommitted: the whitelist route in [app.py#L125-L127](../../app.py#L125-L127) plus the five untracked `static/` files, and the favicon fallback in [app.py#L157-L163](../../app.py#L157-L163). Deployed pages are still the inline-styled legacy booking/login, so today's 404s do not visibly break them, but the merged candidate's booking and student pages depend on these files.

**F20-02 · needs contract decision (deployment identity).** No build or revision endpoint exists, so the deployed revision cannot be verified remotely. Indirect evidence: the deployed `/app/assets/index-Bt6-yKpp.js` returns 200, i.e. the deployed staff bundle hash equals the candidate build, while `/login` and `/student/login` are still inline-styled and `/favicon.ico` 404s. Add a build identifier (commit + build time) to `/api/app/boot` or a `/api/version` route so post-deploy checks are evidence-based.

**F20-03 · needs contract decision (client identity behind two proxy hops).** [nginx_y4.conf#L39-L44](../../nginx_y4.conf#L39-L44) forwards `X-Forwarded-For` with `$proxy_add_x_forwarded_for`, and `ProxyFix(x_for=1)` in [app.py#L112](../../app.py#L112) trusts a single hop. Public traffic arrives through Cloudflare (`server: cloudflare`, `cf-ray` headers), and nginx carries no Cloudflare real-IP restoration, so `request.remote_addr` resolves to a Cloudflare edge address. Because `rate_fail_check` keys its buckets on `request.remote_addr` ([app_utils.py#L69-L91](../../app_utils.py#L69-L91)), the 5-per-minute login throttle is shared across unrelated clients, and audit rows record an edge IP.

**F20-04 · needs contract decision (worker recycling).** [gunicorn_config.py#L15-L18](../../gunicorn_config.py#L15-L18) sets `max_requests = 10` with `preload_app = True` and 2 workers, so each worker recycles every 10 requests. Combined with the in-process `_RATE_BUCKETS`, throttles reset on recycle while request handling pays repeated worker churn.

**F20-05 · blocked (edge behaviour not observable).** `http://report.p4learning-ark.app/booking` returns 200 through the edge instead of the configured 301, and `http://…/.well-known/acme-challenge/…` returns 404, so the HTTP→HTTPS block and ACME location in [nginx_y4.conf#L7-L13](../../nginx_y4.conf#L7-L13) are not visible from the public edge. The probe path resolved through a local egress proxy (`198.18.0.61`), so this needs origin/staging confirmation rather than being read as an nginx failure.

**F20-06 · pass with a maintenance constraint.** `Flask(static_folder=None)` in [app.py#L97](../../app.py#L97) means `/static/*` resolves only the five whitelisted names; `/static/foo.css` and `/static/app/index.html` are 404 by design. No template uses `url_for('static')`; the only references are the three CSS links and the two PNGs loaded relatively from `client.css` (both whitelisted). Any new family asset name silently 404s until it is added to the route whitelist.

## Blocked

- **B20-01:** Staging acceptance (authorized fixture token URL, generated-link origin, deployed-asset and proxy behaviour on staging) — no staging host, credentials or VPN access from this environment; only anonymous production-edge probes were possible.
- **B20-02:** Live Nginx/Gunicorn verification (`nginx -t`, `systemctl status`, socket, access/error logs) — no host access; both configuration files were reviewed statically and are mutually consistent (`bind`/`proxy_pass` share `unix:/tmp/y4_report.sock`, `client_max_body_size 50M` equals `MAX_CONTENT_LENGTH`, `proxy_read_timeout 600s` equals the worker timeout).

## Notes for the integrator

- Release blockers: commit the whitelist route, the favicon fallback and the five `static/` family files; then repeat the anonymous asset sweep after deploy (`/static/client.css`, `/static/student.css`, `/static/booking.css`, `/static/booking-landscape.png`, `/static/journal-landscape.png`, `/favicon.ico`, `/branding/logo_inline.png`, `/student/assets/alpine-3.14.9.min.js`, plus the `/app/assets/*` URLs referenced by the shipped `index.html`).
- The baseline run once reported "真实库 data/y4_students.db 在本次测试运行中被修改" because several Flash agents share this worktree; an isolated rerun was clean (`rc=0`, database mtime unchanged). Run the baseline on a private checkout when recording release evidence.
- Keep the **用户安全手册** disclosure placeholder in the release notes; it renders on the candidate booking page as specified.
