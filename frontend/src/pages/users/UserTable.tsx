import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

import { ROLE_LABEL, ROW_CONTROL_CLASS, userOfficeIds, type Role, type UserRow } from "./model";

type Props = {
  users: UserRow[];
  limited: boolean;
  meId: number;
  busyIds: ReadonlySet<number>;
  locations: { id: number; name: string; active?: boolean }[];
  onRole: (user: UserRow, role: Role) => void;
  onOffice: (user: UserRow, officeIds: number[]) => void;
  onAssessor: (user: UserRow, checked: boolean) => void;
  onScope: (user: UserRow, scope: string) => void;
  onDetail: (user: UserRow, detail: string) => void;
  onM1: (user: UserRow, checked: boolean) => void;
  onM1Admin: (user: UserRow, checked: boolean) => void;
  onToggleActive: (user: UserRow) => void;
  onResetPassword: (user: UserRow) => void;
  onEditAdvisor: (user: UserRow) => void;
  onEditFeishu: (user: UserRow) => void;
  onDelete: (user: UserRow) => void;
};

function StatusBadge({ active }: { active: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex h-[22px] items-center gap-1.5 whitespace-nowrap px-2 text-[12.5px] font-semibold",
        active ? "bg-s0-bg text-s0" : "bg-sunk text-ink-2",
      )}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
      {active ? "启用" : "停用"}
    </span>
  );
}

function Check({
  checked,
  disabled,
  label,
  ariaLabel,
  onChange,
}: {
  checked: boolean;
  disabled: boolean;
  label: string;
  ariaLabel: string;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className={cn("flex items-center gap-1.5 whitespace-nowrap text-sm", disabled && "text-mute")}>
      <input
        type="checkbox"
        className="h-4 w-4 accent-ink"
        checked={checked}
        disabled={disabled}
        aria-label={ariaLabel}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span>{label}</span>
    </label>
  );
}

function LimitedTable({ users, meId, busyIds, onM1, onM1Admin }: Pick<Props, "users" | "meId" | "busyIds" | "onM1" | "onM1Admin">) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>账号</TableHead>
          <TableHead>显示名</TableHead>
          <TableHead>角色</TableHead>
          <TableHead>心有灵析</TableHead>
          <TableHead>心有灵析管理</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {users.map((user) => {
          const canToggle = user.role === "advisor" && user.id !== meId;
          return (
            <TableRow key={user.id}>
              <TableCell className="break-words font-semibold">{user.username}</TableCell>
              <TableCell className="whitespace-nowrap">{user.display_name || "—"}</TableCell>
              <TableCell>{ROLE_LABEL[user.role] || user.role}</TableCell>
              <TableCell>
                <Check
                  checked={user.m1_access === 1}
                  disabled={!canToggle || busyIds.has(user.id)}
                  label="心有灵析"
                  ariaLabel={"心有灵析：" + user.username}
                  onChange={(checked) => onM1(user, checked)}
                />
              </TableCell>
              <TableCell>
                <Check
                  checked={user.m1_admin === 1}
                  disabled={!canToggle || user.m1_access !== 1 || busyIds.has(user.id)}
                  label="心有灵析管理"
                  ariaLabel={"心有灵析管理：" + user.username}
                  onChange={(checked) => onM1Admin(user, checked)}
                />
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

export default function UserTable(props: Props) {
  const { users, limited, meId, busyIds, locations, onRole, onOffice, onAssessor, onScope, onDetail, onM1, onM1Admin, onToggleActive, onResetPassword, onEditAdvisor, onEditFeishu, onDelete } = props;

  const teamScheduling = users.some(u => u.role === "L1" || u.role === "L2" || !!u.calendar_office_id);
  if (limited) {
    return <LimitedTable users={users} meId={meId} busyIds={busyIds} onM1={onM1} onM1Admin={onM1Admin} />;
  }

  return (
    <Table className="min-w-[1290px]">
      <TableHeader>
        <TableRow>
          <TableHead>账号</TableHead>
          <TableHead>显示名</TableHead>
          <TableHead>飞书通知</TableHead>
          <TableHead>角色</TableHead>
          <TableHead>办公室</TableHead>
          <TableHead>测评师</TableHead>
          <TableHead>绑定顾问</TableHead>
          <TableHead>可见学生</TableHead>
          <TableHead>可见内容</TableHead>
          <TableHead>心有灵析</TableHead>
          <TableHead>心有灵析管理</TableHead>
          <TableHead>状态</TableHead>
          <TableHead>操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {users.map((user) => {
          const busy = busyIds.has(user.id);
          const admin = user.role === "admin";
          const bookingOnly = user.role === "booking";
          const calendarOnly = user.role === "L1" || user.role === "L2";
          const active = Boolean(user.is_active);
          const m1AdminEditable = user.role === "advisor" && user.m1_access === 1;
          const hiddenOffices = userOfficeIds(user).filter((id) => !locations.some((l) => l.id === id));
          return (
            <TableRow key={user.id}>
              <TableCell className="whitespace-nowrap font-semibold">{user.username}</TableCell>
              <TableCell className="whitespace-nowrap">{user.display_name || "—"}</TableCell>
              <TableCell>
                {user.feishu_open_id ? (
                  <div className="mb-1 max-w-40 break-all text-xs text-mute">{user.feishu_email || "已绑定"}</div>
                ) : null}
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy || bookingOnly}
                  aria-label={`${user.feishu_open_id ? "修改" : "绑定"}飞书：${user.username}`}
                  onClick={() => onEditFeishu(user)}
                >
                  {user.feishu_open_id ? "修改通知" : "绑定通知"}
                </Button>
              </TableCell>
              <TableCell>
                <select
                  className={ROW_CONTROL_CLASS}
                  value={user.institute_level ?? user.role}
                  disabled={busy}
                  aria-label={"角色：" + user.username}
                  onChange={(event) => onRole(user, event.target.value as Role)}
                >
                  <option value="L1">L1</option>
                  <option value="L2">L2</option>
                  <option value="L3">L3</option>
                  {!user.feishu_only && <>
                    <option value="advisor">顾问</option>
                    <option value="viewer">只读</option>
                    <option value="front">前台</option>
                  </>}
                  {bookingOnly && <option value="booking">仅预约</option>}
                </select>
              </TableCell>
              <TableCell>
                <div className="flex flex-col items-start gap-1">
                  {locations.map((l) => {
                    const checked = userOfficeIds(user).includes(l.id);
                    const primary = l.id === user.office_id;
                    const inactive = l.active === false;
                    return (
                      <label key={l.id} className={cn("flex items-center gap-1 whitespace-nowrap text-[12.5px]", busy && "text-mute")}>
                        <input
                          type="checkbox"
                          className="h-3.5 w-3.5 accent-ink"
                          checked={checked}
                          disabled={busy}
                          aria-label={l.name + "：" + user.username}
                          onChange={(event) => onOffice(
                            user,
                            event.target.checked
                              ? [...userOfficeIds(user), l.id]
                              : userOfficeIds(user).filter((id) => id !== l.id),
                          )}
                        />
                        <span className={cn(primary && "font-semibold")}>{l.name}</span>
                        {primary ? (
                          <span className="border border-line px-1 text-[10.5px] leading-4 text-mute">主</span>
                        ) : null}
                        {inactive && checked ? <span className="text-[10.5px] leading-4 text-attention">停用</span> : null}
                      </label>
                    );
                  })}
                  {userOfficeIds(user).length === 0 ? <span className="text-[12px] text-mute">未绑定</span> : null}
                  {hiddenOffices.length ? (
                    <span className="text-[11px] leading-4 text-mute">另有 {hiddenOffices.length} 间未在本列表</span>
                  ) : null}
                </div>
              </TableCell>
              <TableCell>
                {teamScheduling ? (user.institute_level || "—") : <Check
                  checked={user.is_assessor === 1}
                  disabled={busy || calendarOnly || bookingOnly || user.role === "front" || user.role === "viewer"}
                  label="测评师"
                  ariaLabel={"测评师：" + user.username}
                  onChange={(checked) => onAssessor(user, checked)}
                />}
              </TableCell>
              <TableCell className="whitespace-nowrap">{calendarOnly ? "仅排班" : user.advisor_name || "—"}</TableCell>
              <TableCell>
                <select
                  className={ROW_CONTROL_CLASS}
                  value={user.student_scope || "all"}
                  disabled={busy || admin || calendarOnly || bookingOnly || user.role === "front"}
                  aria-label={"可见学生：" + user.username}
                  onChange={(event) => onScope(user, event.target.value)}
                >
                  <option value="all">全部学生</option>
                  <option value="own">名下学生</option>
                  {(calendarOnly || bookingOnly || user.role === "front") && <option value="none">无档案范围</option>}
                </select>
                {user.role === "front" ? <div className="mt-1 text-[11.5px] text-mute">仅当日预约交接</div> : null}
              </TableCell>
              <TableCell>
                <select
                  className={ROW_CONTROL_CLASS}
                  value={user.detail_level || "full"}
                  disabled={busy || admin || calendarOnly || bookingOnly}
                  aria-label={"可见内容：" + user.username}
                  onChange={(event) => onDetail(user, event.target.value)}
                >
                  <option value="full">完整</option>
                  <option value="summary">概要</option>
                </select>
              </TableCell>
              <TableCell>
                <Check
                  checked={user.m1_access === 1}
                  disabled={busy || admin || calendarOnly || bookingOnly || user.role === "viewer"}
                  label="心有灵析"
                  ariaLabel={"心有灵析：" + user.username}
                  onChange={(checked) => onM1(user, checked)}
                />
              </TableCell>
              <TableCell>
                <Check
                  checked={user.m1_admin === 1}
                  disabled={busy || !m1AdminEditable}
                  label="心有灵析管理"
                  ariaLabel={"心有灵析管理：" + user.username}
                  onChange={(checked) => onM1Admin(user, checked)}
                />
              </TableCell>
              <TableCell>
                <StatusBadge active={active} />
              </TableCell>
              <TableCell>
                <div className="flex flex-wrap items-center gap-1.5">
                  {!user.feishu_only && <Button variant="outline" size="sm" disabled={busy} onClick={() => onResetPassword(user)}>
                    重置密码
                  </Button>}
                  <Button variant="outline" size="sm" disabled={busy} onClick={() => onToggleActive(user)}>
                    {active ? "停用" : "启用"}
                  </Button>
                  <Button variant="outline" size="sm" disabled={busy} onClick={() => onEditAdvisor(user)}>
                    顾问
                  </Button>
                  {user.id === meId || user.feishu_login ? null : (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-attention hover:text-attention"
                      disabled={busy}
                      onClick={() => onDelete(user)}
                    >
                      删除
                    </Button>
                  )}
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
