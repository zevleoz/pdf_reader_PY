type Office = { id: number; name: string; active?: boolean };

export function shanghaiOfficeId(locations: Office[]) {
  return locations.find((office) => office.name === "上海")?.id;
}

/** 授权办公室按办公室列表顺序排列；列表外的 id 保留在末尾，避免丢失授权。 */
function displayOrder(ids: number[], locations: Office[]) {
  const listed = locations.filter((office) => ids.includes(office.id)).map((office) => office.id);
  return [...listed, ...ids.filter((id) => !listed.includes(id))];
}

// The API uses the first authorized office as the account's scheduling default.
// 组织策略：上海优先，其次是原有主办公室，最后按办公室列表顺序。
// 上海停用只是状态提示，不改变“上海优先”的授权策略。
export function primaryOffice(ids: number[], locations: Office[], preferred?: number | null) {
  if (!ids.length) return null;
  const shanghai = shanghaiOfficeId(locations);
  if (shanghai !== undefined && ids.includes(shanghai)) {
    return shanghai;
  }
  if (preferred != null && ids.includes(preferred)) return preferred;
  return displayOrder(ids, locations)[0];
}

export function primaryFirst(ids: number[], locations: Office[], preferred?: number | null) {
  const primary = primaryOffice(ids, locations, preferred);
  if (primary == null) return ids;
  return [primary, ...ids.filter((id) => id !== primary)];
}

export function officeName(locations: Office[], id?: number | null) {
  return locations.find((office) => office.id === id)?.name || "";
}