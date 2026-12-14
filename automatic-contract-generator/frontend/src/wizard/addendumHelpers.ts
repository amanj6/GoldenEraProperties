// Small, testable helpers for the Additional terms step. They only turn the user's own
// answers into wording; they never add a provider, amount or service the user didn't choose.

import type { DraftData } from "../types";

export const SERVICES = ["Electricity and water", "District cooling (chiller)", "Gas", "Internet/TV"];
export const EXIT_WORKS = ["repainting", "pest control", "A/C duct cleaning", "A/C servicing", "professional deep cleaning"];

// Clause blanks that describe the tenant's bills: filled from the utilities answer.
export const UTILITY_VARS = ["bills_list", "tenant_utilities", "final_bills"];

export function joinList(xs: string[]): string {
  const v = xs.map((x) => x.trim()).filter(Boolean);
  if (v.length <= 1) return v[0] || "";
  return `${v.slice(0, -1).join(", ")} and ${v[v.length - 1]}`;
}

type Utility = DraftData["property"]["utilities"][number];

/** "electricity and water (Provider A) and gas" for the services the tenant pays. */
export function tenantBillsText(utilities: Utility[]): string {
  return joinList(
    utilities
      .filter((u) => u.responsible === "tenant" && (u.service || "").trim())
      .map((u) => {
        const name = u.service.trim().replace(/^./, (c) => c.toLowerCase());
        return u.provider?.trim() ? `${name} (${u.provider.trim()})` : name;
      })
  );
}

/**
 * Apply a new utilities list and refresh the bill blanks that were empty or still showed the
 * wording generated from the previous answer. Wording the user typed themselves is left alone.
 */
export function setUtilities(d: DraftData, next: Utility[]): void {
  const before = tenantBillsText(d.property.utilities);
  const after = tenantBillsText(next);
  d.property.utilities = next;
  for (const c of d.clauses) {
    for (const name of UTILITY_VARS) {
      if (!(name in c.vars_def)) continue;
      const cur = c.vars[name];
      if (cur === undefined || cur === null || cur === "" || cur === before) c.vars = { ...c.vars, [name]: after || null };
    }
  }
}

export function exitWorksText(chosen: string[]): string {
  return joinList(EXIT_WORKS.filter((w) => chosen.includes(w)));
}

/** "1 main door key and 2 parking remotes" from the keys list, if the user listed any. */
export function keysText(keys: DraftData["property"]["keys"]): string {
  return joinList(
    keys
      .filter((k) => (k.item || "").trim())
      .map((k) => {
        const item = k.item.trim().replace(/^./, (c) => c.toLowerCase());
        return k.qty ? `${k.qty} × ${item}` : item;
      })
  );
}

/** The standard services first, in their fixed order, then any others in the order given; rows never jump when answered. */
export function orderUtilities<T extends { service: string }>(rows: T[]): T[] {
  const rank = (r: T) => {
    const i = SERVICES.findIndex((s) => s.toLowerCase() === r.service.toLowerCase());
    return i < 0 ? SERVICES.length : i;
  };
  return rows
    .map((r, i) => [r, i] as const)
    .sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1])
    .map(([r]) => r);
}
