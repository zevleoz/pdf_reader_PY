# Flash 08 · 员工身份、角色与系统管理 审计

- 候选：`profiling-stage6-release` HEAD `048565c`（本报告在隔离检出 `.worktrees/flash-08-staff-identity`，分支 `flash-08/staff-identity`，已把 release 检出的本地家族改动以补丁方式带入）
- 审计日期：2026-11-29
- 数据库：全新临时 SQLite（`DATABASE_URL` 在 import 前设置），合成员工/学生/预约/问卷记录
- 覆盖：17 个 Flask 方法绑定（`interface-audit-inventory.md` Flash 08 段）+ `/app/users`、`/app/settings` 两个员工 SPA 路由

## 基线

| 命令 | 结果 |
| --- | --- |
| `python -m pytest -q test_login_platforms.py test_account_password.py test_account_visibility.py test_guard_hardening.py` | 109 passed |
| 修复后同四套 + `test_m1dp_admin.py test_task_h_offices.py test_task_k_default_assessor.py test_s5_booking_handoff.py test_app_shell.py` | 181 passed |

运行期证据来自独立的 Flask 探针脚本（临时 SQLite，`python app.py` + 真实浏览器）。以下每行都给出来源与复现要点。

## 逐行结论

| # | 方法 · 路由 | 调用方 | 期望角色 | 契约与实测 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | GET `/api/account` | `Settings.tsx:34` | admin / advisor / viewer | 200 `{ok, username, display_name, role, role_label}`；未登录 401 `{ok:false}`；front 403 | pass |
| 2 | POST `/api/account/password` | `Settings.tsx:72` | 同上，需 `X-CSRF-Token` | 缺 token 403；当前密码错 400；两次不一致 400；成功 200 且旧密码立即失效、当前会话保留；并发两次只成功一次 | pass |
| 3 | GET `/api/admin/check` | `Users.tsx:92`、`Minutes.tsx:75`、`frontend/src/pages/minutes/migration.test.mjs` | 无（公开） | 恒 200；未登录 `authenticated:false, user_id:null`；已登录返回 `user_id/role/display_name/advisor_name` | pass |
| 4 | POST `/api/admin/login` | `templates/login.html:94` | 无 | 成功 200 + `Set-Cookie: HttpOnly; SameSite=Lax; Expires=+7d`；错密 401；缺账号 400「系统已升级…」；空 body 400；同 IP 连续 5 次失败后 429 | pass（限流副作用见 D3） |
| 5 | POST `/api/admin/logout` | `frontend/src/lib/boot.ts:20` | 已登录 | 200 `{ok:true}` 并清会话；`/api/admin/check` 随后 `authenticated:false`；不校验 CSRF | pass（D4） |
| 6 | GET `/api/admin/version` | 系统页/运维 | admin | 200 `{ok:true, commit:"048565c"}`；advisor 403；未登录 401 | pass |
| 7 | GET `/api/docs` | 导航「API 文档」（admin，`blank`） | 无（公开文档） | 200 `text/html`，34690 字节；front 账号被前台守卫 403（D5） | pass |
| 8 | GET `/api/users` | `Users.tsx:71`、`users.html:161` | admin；advisor 仅当「心有灵析管理」 | admin 返回 13 字段（含 `office_ids/created_at/student_scope/detail_level/m1_access/m1_admin`），无 `password_hash`；受限账号 `limited:true` 且仅 6 字段、只列启用账号；viewer/普通 advisor 403；未登录 401 | pass |
| 9 | POST `/api/users` | `Users.tsx:161`、`users.html:299` | admin | 200 `{ok:true,id}`；重名 400「用户名已存在」；非法角色 400；front/测评师无办公室 400 | pass（D1、D2） |
| 10 | PUT `/api/users/<id>` | `Users.tsx:137`、`users.html:270` | admin；受限账号仅 `m1_access/m1_admin` 且不能改自己 | 自我停用 400；最后一个启用 admin 降权/停用 400；非法角色 400；不存在 404；改密后旧密码 401、新密码 200；办公室收缩返回 `reassignments`；权限变更对既有会话立即生效（scope→all、detail→summary、role→viewer、停用→401）；受限账号改角色/碰 admin 403 | pass（F3 已修） |
| 11 | DELETE `/api/users/<id>` | `Users.tsx:266`、`users.html:371` | admin | 自我删除 400；最后一个 admin 400；被业务记录引用时曾抛 `IntegrityError`（500），现 400「…无法删除；请改为停用」；有未完成预约时 400；无引用时 200 并清理 `user_offices / assessor_office_settings / assessor_availability / office_default_assessors` | **fail → 已修（F1）** |
| 12 | GET `/healthz` | 反代/存活检查 | 无 | 200 `{ok:true}`；数据库不可用时 503 `{ok:false}`；不返回任何数据 | pass |
| 13 | GET `/login` | 直接访问、`login_required` 跳转 | 无 | 200 HTML；已登录仍显示登录表单（D6）；`?next=/\evil.example` 不再外跳（F2 已修，浏览器实测停在 `/platforms`） | **fail（安全）→ 已修（F2）** |
| 14 | GET `/logout` | 平台页「退出」、用户直敲 | 任意已登录 | 302 `/login` 并清会话；front 账号放行 | pass |
| 15 | GET `/platforms` | 登录后落点、`/` 分流 | 已登录 | admin 200 两张卡片；viewer → `/app/students`；advisor（无 M1）→ `/app/workbench`；front → `/app/handoff`；未登录 → `/login?next=/platforms` | pass |
| 16 | GET `/system/settings` | 旧导航回退 | admin / advisor / viewer | 302 `/app/settings`；front 403 JSON「前台账号只能处理预约与账号交接」；未登录 → `/login` | pass（D5） |
| 17 | GET `/system/users` | `Users.tsx:316`「旧版用户管理」 | admin；advisor 仅受限账号 | admin 200 `users.html`；受限账号 200 且 `limited=True`；普通 advisor 403 页面；front 403 JSON；未登录 → `/login` | pass（D5） |
| 18 | SPA `/app/users` | 左侧导航「系统 · 用户管理」 | admin（受限账号只见开关） | 200 注入 `csrf-token` meta、`Cache-Control: no-store`；未登录 302 `/login?next=/app/users`；列表显示 4 个合成账号；advisor 直达显示「无权访问」状态块 | pass |
| 19 | SPA `/app/settings` | 导航「设置」/ `/system/settings` | admin/advisor/viewer | 200；「账号与密码」表单含只读登录名、当前/新/确认密码；front 被 `FrontGate` 退回 `/handoff` | pass |

## 缺陷与修复

### F1 · 删除被业务记录引用的账号直接 500（严重）

- 现象：`DELETE /api/users/3`（该账号有 First Touch 会谈或办公室默认测评师配置）抛出 `sqlite3.IntegrityError: FOREIGN KEY constraint failed`，生产语义为 500；同时删除不会清理 `user_offices`、`assessor_availability`，SQLite 复用自增 id 时新账号会继承旧排班。
- 修复：[db.py](../../db.py) 新增 `user_references()`（按外键动态检查所有指向 `users.id` 的表）与 `has_unfinished_bookings()`，`delete_user()` 先拦截再清理账号自身配置行；[system.py](../../blueprints/system.py) 将 `ValueError` 映射为 400 JSON，SPA/旧页均能显示原因。
- 验证：探针复现前后 500 → 400；新增测试 `test_delete_is_refused_when_records_reference_the_account`、`test_delete_is_refused_while_bookings_are_unfinished`、`test_delete_clears_account_owned_configuration`。

### F2 · 登录 `?next=` 开放重定向绕过（安全）

- 现象：`templates/login.html` 只判断 `startsWith('/') && !startsWith('//')`，而浏览器把 `/\evil.example` 规范化为 `//evil.example`，登录后可被带到外部站点。
- 修复：抽出 `safeNext()`，拒绝反斜杠、控制字符，并用 `new URL(raw, origin)` 校验同源后只取 path/search/hash。
- 验证：真实浏览器打开 `/login?next=/%5Cevil.example` 登录后停在 `127.0.0.1:5055/platforms`；正常 `/app/users` 仍可正常回跳。

### F3 · 心有灵析管理标记可被预埋（权限蔓延）

- 现象：管理员 `PUT /api/users/<id>` 传 `{m1_access:0, m1_admin:1}` 返回 200，标记落库；日后打开 `m1_access` 时该账号被动获得管理身份。受限的「心有灵析管理」接口本身会拒绝同样组合，两处契约不一致。
- 修复：[db.py](../../db.py) `create_user` / `update_user` 以 `effective_account_settings` 计算落库值，权限关闭时管理标记存 0。
- 验证：探针显示 `{m1_access:0,m1_admin:1}` → 打开 `m1_access` 后仍为 0；新增测试 `test_m1_admin_flag_cannot_be_stored_while_m1_access_is_off`。

## 需要契约决策

| 编号 | 事项 | 证据 | 建议 |
| --- | --- | --- | --- |
| D1 | `/api/users` 的 POST/PUT/DELETE 不校验 `X-CSRF-Token`，而 `/api/account/password` 校验 | 探针：无 token 的 `POST /api/users` 返回 200；`templates/users.html` 旧页也不发该头 | 目前依赖 `SameSite=Lax` 兜底。若要统一，需同时改旧页并放开测试夹具；属跨工单契约变更，未擅自修改 |
| D2 | `office_id` / `office_ids` 不校验办公室是否存在 | `POST /api/users {role:advisor, office_id:9999}` → 200，`list_user_office_ids` 返回 `[9999]`；PUT 同样接受 | 归属 Flash 02 的办公室契约：建议在 `db.create_user/update_user` 校验 `locations`，返回 400「办公室不存在」；测试夹具需同步补 `ensure_locations()` |
| D3 | 登录限流按 IP 计数，达到阈值后即使密码正确也 429 | 同 IP 第 6 次请求 429，正确密码同样被拒 | 办公网 NAT 下会连带锁定；可考虑按 `(IP, username)` 或成功登录后返还配额，属产品决策 |
| D4 | `POST /api/admin/logout` 与 `GET /logout` 均不校验 CSRF | 探针：无 token 的 POST 200；GET 302 | 登出 CSRF 危害低，保持现状可接受，需在契约里写明 |
| D5 | 前台账号访问公开页面（`/api/docs`、`/system/*`）得到 JSON 403 而不是品牌错误页 | 探针：front `GET /api/docs` → 403 `{ok:false,...}`，浏览器直接显示 JSON | 前台守卫对所有非白名单路径返回 JSON；语义正确但呈现不一致，建议交给 Flash 20 统一页/接口分流 |
| D6 | 已登录访问 `/login` 仍显示登录表单（200），不回跳平台页 | 探针：带会话 `GET /login` → 200 HTML | 可保持（便于切换账号），但应在交接文档里明确 |

## 跨工单交接

- **02 / 03**：删除账号时 `bookings.created_by`（经办人）与 `assessor_id` 无外键。已拦截「有未完成预约的测评师」，但历史预约的经办人姓名会失去解析来源，需在预约/交接视图确认降级展示。
- **02**：办公室 id 校验（D2）与 `assessor_availability` 清理属预约域契约，建议一并确定。
- **09 / 10 / 20**：会话权限即时生效依赖 `invalidate_session_user()` + 60 秒 TTL；本次已用既有会话验证 scope/detail/role/停用四类变更，多 worker 场景仍以 TTL 收敛。
- **20**：`/app/users`、`/app/settings` 深链、`csrf-token` meta 注入与 `no-store` 均正常；`static/app` 构建产物为候选自带版本，未在本工单重建。

## 未覆盖与限制

- 部署态（Nginx/Gunicorn、HTTPS、真实 `PERMANENT_SESSION_LIFETIME`）未在本工单验证，属 Flash 20。
- 浏览器验证时子代理多次新建上下文导致会话丢失，`DELETE` 一度返回 401；服务端日志确认最后一次为 400 且消息正确，对话框渲染路径由代码与 400 响应体共同确认，未截到渲染截图。
- 未测试 PG 后端；`user_references()` 使用 SQLAlchemy inspector，SQLite 与 PG 均适用，但仅在 SQLite 上跑过。
- 所有测试数据为合成账号（`audit-admin` 等），临时库已删除，报告不含任何真实凭据或分享 token。
