# Flash 05 · 一次性问卷链接审计

- 候选：`profiling-stage6-release` 工作树，HEAD `048565c` + 本地家庭场改动（与库存采集同一基线）；库存见 [interface-audit-inventory.md](../agent_instructions/interface-audit-inventory.md#flash-05-one-time-questionnaire-links)。
- 范围：`/q/<token>` 三个路由（作答页 / 云端草稿 / 提交），含原生表单降级与 JSON 契约。
- 环境：每晚全新 SQLite（`DATABASE_URL=sqlite:///<tmp>/audit.db`，导入前设置）、合成学生与合成问卷、本机 Flask（127.0.0.1:5105）+ 真实 Chromium。未在 staging 复跑（本工单无部署期专属行为，链接域名与反向代理归 06/20）。
- 结论：提交主链路 **通过**；1 项 **fail**（草稿接口可被非 JSON 请求清空），3 项待契约决定，3 项契约注释。

## 逐条结果

| # | 方法 · 路由 | 调用方 | 期望角色 | 契约（实测） | 验证 | 结果 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `GET /q/<token>` · [`link_form`](../../blueprints/questionnaires.py#L530) | 学生浏览器（链接来自 06 的 `build_package` / `reissue_assignment` 文本） | 匿名；不读 staff/student session（staff 会话同页同结果，R24） | 200 `text/html` 服务端渲染：`Y4Q{mode:"link", aid, formAction, draftUrl, draft, serverAt}` + 无 JS 整页表单；无效/被替换 token → 404 message；已用、已提交、已过期 → 200 message | R1–R4、R13、R17、R19、R20、R21；Chromium 首屏 0/3、降级表单隐藏 | pass |
| 2 | `POST /q/<token>/draft` · [`link_draft`](../../blueprints/questionnaires.py#L564) | 作答页 Alpine `flush()`（800ms 防抖 + 退避重发） | 匿名，token 即凭证（`/q/` 不校验 CSRF） | JSON `{answers}` → `{ok:true}`；未知 token → 404 `{ok:false}`；已用/已过期/已提交 → 400；不校验答案合法性 | R5–R8、R13 | **fail**（F1），其余 pass |
| 3 | `POST /q/<token>/submit` · [`link_submit`](../../blueprints/questionnaires.py#L587) | 作答页 `submit()`；无 JS 时整页表单 POST | 匿名 | JSON：`{ok:true}` / 400 `{ok:false, error, errors:["第 N 题…"]}`；表单：200 成功页 / 400 重渲染。成功后 `assignment→submitted`、`assignments.submitted_at`、`assignment_tokens.used_at`、`responses` 一条 `submitted_via="link"`、草稿删除 | R9–R16、R19、R22 | pass |

自动 `HEAD`/`OPTIONS` 按库存归属同一规则：`GET` 路由 `Allow: HEAD, GET, OPTIONS`，`POST` 路由 `Allow: POST, OPTIONS`，均 200。

## 链接状态矩阵（实测）

| 状态 | 作答页 | 草稿 | 提交 |
| --- | --- | --- | --- |
| 有效 | 200 表单 + 草稿回填 | 200 | 200，落库并作废 token |
| 已作废（重新生成后旧链接） | 404「链接无效或被替换」 | 404 | 404 |
| 已使用 | 200「问卷已提交 · 已使用过」 | 400 | 400「不能重复提交」 |
| 已过期 | 200「链接已过期」 | 400 | 400 |
| 任务已提交（`delivery=both` 走账号提交、token 未用） | 200「问卷已提交」 | 400 | 400「该问卷已提交，请勿重复提交」 |
| 任务已拒绝（`rejected`，token 仍存活） | 200 可填表单（F2） | 200（F2） | 400「该任务当前不可提交」 |
| 题库停用（`is_active=0`） | 200 可填表单（F3） | 200 | **200 受理**（F3） |

一次提交只留一条原始答案、且归属正确学生：并发两个请求时一个 200、一个 400，`responses` 仍为 1 行（`ux_responses_assignment` 兜底生效）。

## 发现

**F1 · fail · 中 · 非 JSON 草稿请求会清空已存草稿**
`link_draft` 只读 `_json_body()`，任何非 JSON 的 POST（错误 `Content-Type`、跨站表单、代理改写）都得到 `{}` 并 `save_draft(aid, {})`，静默覆盖学生已同步的草稿。复现：`test_questionnaire_link_access.py::test_non_json_draft_post_must_not_wipe_saved_draft`（`xfail(strict=True)`，当前失败）。建议改为「非 JSON 直接 400」或「body 缺失时不改写」；属公开契约变更，需 integrator 认可后再改。

**F2 · needs contract decision · 中 · 已拒绝任务仍可打开链接并写入草稿**
`link_form` 只拦 `submitted`，`reject_assignment` 不撤销 token，因此被拒任务仍渲染可填表单、草稿 200，只有提交时才 400「该任务当前不可提交」。建议二选一：作答侧仅接受 `sent`（其余显示「任务不可用」），或拒绝时一并作废 token（归 06）。

**F3 · needs contract decision · 中 · 题库停用不拦截已发链接**
`get_questionnaire` 不按 `is_active` 过滤，停用后已发链接仍可提交成功（R21）。需要产品口径：已发出的链接是否随题库下架失效。若需要，三条路由都要加 `is_active` 校验（归 07 的题库开关）。

**F4 · note · 低 · 原生表单重复提交显示 JSON 错误体**
无 JS 路径首次提交返回 200 HTML 成功页；浏览器刷新/回退重提返回 `application/json` 400，学生看到裸 JSON。建议非 JSON 请求的失败也渲染 `message.html`，或成功后 303 到 GET。

**F5 · note · 低 · 状态码语义不一致**
无效/被替换 → 404，已用/已过期 → 200。页面文案正确，但监控与缓存层无法用状态码区分；如需可观测性再统一。

**F6 · hardening · 低 · `/q/` 页面缺 `Cache-Control: no-store`**
链接页含学生姓名与作答内容。建议对 `/q/` 前缀加 `no-store`（可复用 partner 路由的 after_request 写法）。

**F7 · note · 低 · 分发文案硬编码「7 天内有效」**
`build_package` 文案写死 7 天，`reissue_assignment(ttl_days=…)` 传其它值时文案不符（归 06）。

补充：`/q/` 三条路由不校验 CSRF（token 即凭证），无 JS 表单里的 `csrf_token` 隐藏域从不被验证，别把它当作防护；令牌为 32 字符随机串，路径不可枚举。

## 证据

```sh
# 契约测试（独立临时库，自动隔离真实库）
python -m pytest -q test_questionnaire_link_access.py \
  test_dp15_student_access.py test_student_questionnaire_ui.py test_questionnaire_deletion.py

# 手工复跑（token 已脱敏，需先在独立库中 qs.issue_token 生成）
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:<port>/q/<token>
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"answers":{"q1":"1"}}' http://127.0.0.1:<port>/q/<token>/draft
```

- 基线（改动前）：`test_dp15_student_access.py test_student_questionnaire_ui.py test_questionnaire_deletion.py` → 25 passed。
- 基线 + 新增契约测试 → 36 passed、1 xfailed（F1）。
- Chromium（真实浏览器，合成学生）：首屏 3 题向导 0/3 → 作答后「已同步云端」→ 刷新显示「已恢复你上次的作答」且 3/3 → 提交显示「提交成功」；回访同一链接显示「问卷已提交」；过期链接显示「链接已过期」；伪造 token 404。数据库侧同一条任务 `status=submitted`、`used_at` 已写、`responses` 一条 `submitted_via=link`。
- 跨工单交接：本次没有 06 会话产出的字面 URL，改用 `confirm/reissue` 同一代码路径的 `qs.issue_token` 生成链接，并验证了重新生成后旧链接 404、新链接 200。仍有 1 项未覆盖：**未在 staging 上验证 06 生成的真实带域名链接**（归 20 的部署期检查）。

## 变更与待办

- 新增 `test_questionnaire_link_access.py`（11 passed、1 xfail），覆盖此前 `/q/` 仅 1 条提交用例的空缺。
- 未改动生产代码：F1 的修法是公开契约变更，等 integrator 拍板；F2/F3 跨 06、07，需要契约结论。
- 集成方在合并候选上需复核：`app.py` 的 `/q/` 前缀是否需要 no-store、拒绝/停用语义、以及 06 的分发文案与域名。
