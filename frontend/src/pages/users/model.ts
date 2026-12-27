export type Role = "L1" | "L2" | "L3" | "advisor" | "viewer" | "front";

export type UserRow = {
  id: number;
  username: string;
  display_name: string;
  role: Role | string;
  institute_level?: "L1" | "L2" | "L3" | null;
  advisor_name?: string;
  feishu_email?: string;
  feishu_open_id?: string;
  feishu_only?: boolean;
  feishu_login?: boolean;
  student_scope?: string;
  detail_level?: string;
  m1_access?: number;
  m1_admin?: number;
  is_active?: number;
  is_assessor?: number;
  office_id?: number | null;
  office_ids?: number[];
  calendar_days?: number;
  calendar_office_id?: number | null;
};

export type ListResponse = { ok: boolean; users: UserRow[]; feishu_login_enabled?: boolean; limited?: boolean; error?: string };

export type CheckResponse = {
  ok: boolean;
  authenticated: boolean;
  user_id: number | null;
  role: string | null;
  display_name: string;
  advisor_name: string;
};

export type Me = {
  user_id: number;
  role: string;
  display_name: string;
  advisor_name: string;
};

export type CreatePayload = {
  username: string;
  password: string;
  role: Role;
  advisor_name: string;
  display_name: string;
  student_scope: string;
  feishu_email: string;
  detail_level: string;
  m1_access: number;
  is_assessor: number;
  office_id: number | null;
  office_ids: number[];
};

export function userOfficeIds(user: UserRow): number[] {
  if (user.office_ids && user.office_ids.length) return user.office_ids;
  return user.office_id == null ? [] : [user.office_id];
}

export const ROLE_LABEL: Record<string, string> = { L1: "L1", L2: "L2", L3: "L3", admin: "L3", advisor: "顾问", viewer: "只读", front: "前台", booking: "仅预约" };

export const ROLE_DEFAULTS: Record<Role, { student_scope: string; detail_level: string; m1_access: boolean }> = {
  L1: { student_scope: "none", detail_level: "summary", m1_access: false },
  L2: { student_scope: "none", detail_level: "summary", m1_access: false },
  L3: { student_scope: "all", detail_level: "full", m1_access: true },
  advisor: { student_scope: "own", detail_level: "full", m1_access: true },
  viewer: { student_scope: "all", detail_level: "summary", m1_access: false },
  front: { student_scope: "none", detail_level: "summary", m1_access: false },
};

export const PERM_OK = "权限已更新，最多 1 分钟内生效";

export const CONTROL_CLASS =
  "h-9 w-full border border-input bg-background px-2 text-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-50";

export const ROW_CONTROL_CLASS =
  "h-8 border border-input bg-background px-2 text-[12.5px] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-50";
