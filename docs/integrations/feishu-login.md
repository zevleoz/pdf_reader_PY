# 麦田员工飞书登录

适用中国版飞书企业自建应用。只在用户登录时开通账号。启用前先保留一个能用密码登录的 L3，并确认指定群只由可信管理员邀请成员。

## 本机预览

在此工作树执行 `python3 scripts/feishu_login_preview.py`，打开 [员工登录](http://127.0.0.1:5187/login)。仅监听本机，禁用外联，使用临时 SQLite 和独立 Cookie，重启即重置。正式应用没有模拟授权入口。不要输入真实密码。

- 新老师点「使用飞书登录」再选「新老师」。进入确认页时没有产生员工账号。确认开通后进入 L1 手册，[退出](http://127.0.0.1:5187/logout)再选「上次的新老师」可验证一步登录。
- 已有 L3 可在登录页展开「其他登录方式」后选「绑定已有账号」，也可从首次确认页直接进入绑定，点「本机模拟 · 填入示例 L3」，提交后选「授权本人的工作飞书」。进入选择平台页，再选「麦田 Family Institute」。绑定冲突可以在同一选择页选已绑定另一位 L2 的飞书。
- 主入口可模拟已绑定 L2、取消、群外、其他组织和飞书不可用。每次需要切换身份时先退出。登录预览只开放部分工作区功能。
- 在另一个终端运行 `python3 scripts/check_feishu_preview.py`。需安装 Playwright、Chromium 和 WebKit，可用 `--screenshots 目录` 保存虚构数据截图。检查会在临时库开户和绑定示例 L3，试用前可重启预览。独立的服务端测试用 `python3 -m pytest -q test_feishu_login.py test_y4_journey.py`。

## 单机真实授权联调

仅在开发者后台允许回环地址时使用。为同一应用临时添加 `http://127.0.0.1:5188/auth/feishu/callback`，保留正式 HTTPS 地址。若平台拒绝，改用获批的 HTTPS 测试环境，不要改正式站的校验或开放公网隧道。

1. 工作树的私有文件 `.env.feishu-login.local` 只需三行 `KEY=value`，分别为 `FEISHU_APP_ID`、`FEISHU_LOGIN_TENANT_KEY`、`FEISHU_LOGIN_CHAT_ID`。勿放入密钥。执行 `python3 scripts/feishu_login_local.py`，按终端提示粘贴应用密钥。启动前会只读检查教师群。
2. 在同一台电脑的浏览器打开 [5188 登录页](http://127.0.0.1:5188/login)。展开「其他登录方式」并选「绑定已有账号」，输入临时账号 local 和终端给出的一次性环境密码，再授权本人的工作飞书。选研究院并退出，再点「使用飞书登录」，确认仍进入原 L3。不要输入正式员工密码。
3. 在独立一次运行中测试新人。正常退出后再登录应仍为原 L1。临时库与真实账号库完全隔离，退出程序即销毁。状态文件 `.env.feishu-login.status` 只记固定状态码，不记录用户、口令、令牌或查询串。
4. 按 Ctrl+C 停止服务，移除飞书后台的临时回环地址。单机验证不覆盖正式域名、手机或飞书内置浏览器。

## 在飞书里配置

1. 进入[飞书开发者后台](https://open.feishu.cn/app)，打开已有的企业自建应用。在「添加应用能力」中启用机器人。需要从工作台打开时，再启用网页应用，将电脑和手机主页设为 `https://report.p4learning-ark.app/login`。
2. 在「开发配置 → 安全设置 → 重定向 URL」添加下面的完整地址。若服务使用其他域名，同时修改飞书和服务器配置，并从该域名进入登录页。
   ```text
   https://report.p4learning-ark.app/auth/feishu/callback
   ```
3. 在「权限管理」为应用身份开通「查看群成员」`im:chat.members:read`。无需读取群消息、发送消息或通讯录全量访问。登录用[用户身份授权](https://open.feishu.cn/document/authentication-management/access-token/obtain-oauth-code)，群成员检查用机器人应用身份。
4. 在「应用发布 → 版本管理与发布」创建版本，将可用范围先设为管理员和一位测试老师，申请发布并等待审批。通过测试后扩到正式老师。[发布说明](https://open.feishu.cn/document/best-practices/intro-to-custom-app-review?lang=zh-CN)
5. 在飞书电脑端打开指定内部教师群，点「… → 设置 → 群机器人 → 添加机器人」，搜索并添加同一应用的机器人。将群设置为受控入群。[飞书群机器人说明](https://open.feishu.cn/document/client-docs/bot-v3/how-to-use-bot-in-feishu?lang=zh-CN)
6. 在[API 调试台](https://open.feishu.cn/api-explorer)选择该应用，搜索「获取群成员列表」，在 chat_id 参数旁选择目标群，复制 `oc_` 开头的群 ID。用应用身份测试[获取群成员列表](https://open.feishu.cn/document/server-docs/group/chat-member/get)，member_id_type 选 open_id。再用你本人的用户身份授权，调用「获取用户信息」`GET /open-apis/authen/v1/user_info`，取你所在组织的 `data.tenant_key`。只记录群 ID 和企业标识，无需复制群名单、用户令牌或授权码。

## 服务器启用

**部署前先准备私有资料。** 登录和手册确认流程同时影响新老 L1，包括密码登录。将 `faq.txt`、`reference.txt` 和 `bank.txt` 以只读方式提供给获准阅卷的应用服务，在服务环境设置 `Y4_TRAINING_DIR` 为目录绝对路径。不要放在静态目录或提交到 Git。未指定时默认读取本机 `training/y4/`。

先运行 `python3 scripts/check_staff_training.py`，核对章节、题库和默认试卷，检查通过后再切换流量。资料缺失会阻止对应学习步骤，未确认手册的 L1 无法进入排班。仅本机隔离预览和测试使用虚构示例资料。

在网站服务的密钥管理中使用同一应用的 `FEISHU_APP_ID` 和 `FEISHU_APP_SECRET`，以及强随机 `SECRET_KEY`。不要把密钥、令牌或授权回调查询串提交到 Git 或发到聊天。正式环境设置 `Y4_ENV=production`，使用 HTTPS 和安全会话 Cookie。联调前检查反向代理、应用访问日志和监控，确保回调路径不记录查询串。仓库中的 Nginx 和 Gunicorn 配置未显式做回调脱敏，需核对实际环境，不能默认已处理。

```dotenv
FEISHU_LOGIN_CHAT_ID=oc_替换为指定群ID
FEISHU_LOGIN_TENANT_KEY=替换为本企业标识
FEISHU_LOGIN_REDIRECT_URI=https://report.p4learning-ark.app/auth/feishu/callback
```

在已加载上述变量的服务环境执行 `python3 scripts/check_feishu_login.py`。检查只读群成员，不发消息。部署新版本并重启服务，启动时自动补齐登录身份列、唯一索引和临时确认表 `feishu_enrollments`。三项登录变量留空时网站沿用原密码登录。群检查只验证读取权限，网页授权还需进行一次真实登录。

## 上线顺序

1. 管理员及已有账号的老师首次使用时，先点「其他登录方式 → 绑定已有账号」，验证原账号密码，再授权本人工作飞书。误点「使用飞书登录」后若看到首次确认页，请选「绑定已有账号」。系统会取消待开户状态，在原密码通过后重新发起授权。通知绑定只决定消息接收人，不能单独用来登录。已绑定原账号可继续使用密码。
2. 没有账号的群成员点「使用飞书登录」，核对本人身份，选择「我没有员工账号，确认开通 L1」。服务端重新查群后才会创建仅限飞书登录的 L1，默认可从开户时启用的办公室选择地点。第一位 L1 或 L2 会触发系统现有的团队排班机制。若尚未启用，请在开放群登录前由 L3 先发布排班，避免办公室临时无可约时段。
3. 管理员在「研究院总览 → 账号管理 → 研究院成员」核对员工和登录名，再调整 L2 或 L3。L3 有完整管理权限。调级后重新登录保留分配结果。同名不会合并或继承权限。若误开重复账号，先停用误开的账号，核对两边排班和身份后再由维护人员处理，避免把历史记录合并给错误的人。
4. 群外、跨企业、停用、授权失败或无法读取群时不允许飞书登录。每次飞书登录重新检查群成员。已登录的飞书会话按服务进程最多缓存 5 分钟群资格，下一次请求时复核。退群不删除历史账号、原密码或已发布排班。离职时请在网站停用账号并处理待交接的预约。停用会在账号缓存刷新后生效，最长约 60 秒。
5. 回退时清空登录变量并重启。已绑定密码的账号保留密码登录，纯飞书账号需等恢复配置后再登录。应用、企业或群的变更应先核对已有身份映射。

## 授权与开户边界

沿用[授权码与 PKCE](https://open.feishu.cn/document/authentication-management/access-token/obtain-oauth-code)、[换取用户令牌](https://open.feishu.cn/document/authentication-management/access-token/get-user-access-token)和[获取用户信息](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/authen-v1/user_info/get)。回调校验会话中的 state 和发起时间，授权码只兑换一次。按企业和应用内的 open_id 识别登录身份，姓名、电话和邮箱均不用于合并账号。通知接收人命中已有员工时只提供绑定路径。浏览器已登录员工账号时也不会另开新账号。

首次确认独立限时 5 分钟。临时表保存随机票据的摘要、飞书 open_id、显示名和过期时间，不保存授权码、用户令牌或密码。票据与应用、企业、群、回调地址及当前会话关联。确认页只展示本人的显示名。POST 同时校验表单防伪令牌和本次票据，数据库一次性核销，再复查群资格及登录、通知绑定。返回登录方式或重新发起授权会撤销待开户票据。未提交的过期记录在下次签发时清理。已有员工若没有任何绑定且明确选择了新开户，仍可能产生重复账号，开放前应优先完成原有员工绑定。

## 测试环境验收

- [ ] 应用管理员核实审批、测试范围、网页首页、机器人在群内和查看群成员权限。服务管理员核实 HTTPS 域名完全一致、会话密钥跨进程一致、日志脱敏并完成只读群检查。
- [ ] 使用隔离测试数据和可用密码的 L3。先确认每个办公室余位，再试原账号绑定、再次登录、密码回退，核对原用户 ID、排班、预约与培训进度。L3 经 `/platforms` 进入 `/app/institute`。
- [ ] 新老师确认前无账号，确认后仅开通 L1。所有 L1 先进入 `/app/handbook`，逐节读完并手动确认后才可进入排班或报名 L2。再次登录进入本人选择的首页，默认 `/app/calendar`。L2 直接进入排班。再登录用户 ID 不变。外部预约入口不要求员工飞书。
- [ ] 分别在桌面、手机和飞书内置浏览器检查首次授权、取消重试、超时返回、切换组织、键盘焦点、窄屏输入和重新登录。只用测试身份验证群外、停用、绑定冲突和读群失败，确认没有新增权限。
