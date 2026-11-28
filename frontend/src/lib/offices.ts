type Office = { id: number; name: string };

export function shanghaiOfficeId(locations: Office[]) {
  return locations.find((office) => office.name === "上海")?.id;
}

// The API uses the first authorized office as the account's scheduling default.
export function primaryFirst(ids: number[], locations: Office[], preferred?: number | null) {
  const shanghai = shanghaiOfficeId(locations);
  const primary = shanghai !== undefined && ids.includes(shanghai) ? shanghai : preferred;
  if (primary == null || !ids.includes(primary)) return ids;
  return [primary, ...ids.filter((id) => id !== primary)];
}
