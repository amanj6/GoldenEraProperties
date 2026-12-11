import { formatAED, formatDate } from "./format";
import type { Clause, DraftData } from "./types";

// Mirrors backend/app/clauses.py render_clause for live preview (server is authoritative).
const VAR_RE = /\{\{\s*([a-z0-9_]+)\s*\}\}/g;
const FURN: Record<string, string> = { furnished: "furnished", unfurnished: "unfurnished", partly_furnished: "partly furnished" };

function bound(source: string, d: DraftData): string | null {
  if (source === "furnishing") return FURN[d.property.furnishing] ?? null;
  if (source === "property_usage") {
    const v = d.fields.property_usage?.v;
    return v ? String(v).toUpperCase() : null;
  }
  if (source === "security_deposit") {
    const v = d.fields.security_deposit?.v;
    return v === null || v === undefined || v === "" ? null : formatAED(v);
  }
  return null;
}

export function resolveVar(name: string, c: Clause, d: DraftData): string | null {
  const def = c.vars_def[name];
  const raw = c.vars[name];
  if (!def) return raw === undefined || raw === null || raw === "" ? null : String(raw).trim() || null;
  if (def.kind === "bound") return bound(def.source!, d);
  if (raw === undefined || raw === null || raw === "") return null;
  if (def.kind === "money") return typeof raw === "number" ? formatAED(raw) : null;
  if (def.kind === "date") return formatDate(raw);
  if (def.kind === "choice") {
    for (const o of def.options || []) {
      if (typeof o === "string" && o === raw) return o;
      if (typeof o === "object" && o.value === raw) return o.text;
    }
    return null;
  }
  return String(raw).trim() || null;
}

export function renderClause(c: Clause, d: DraftData): { text: string; missing: string[]; parts: { text: string; missing?: boolean }[] } {
  const missing: string[] = [];
  const parts: { text: string; missing?: boolean }[] = [];
  let last = 0;
  const text = c.text.replace(VAR_RE, (m, name: string, offset: number) => {
    parts.push({ text: c.text.slice(last, offset) });
    last = offset + m.length;
    const v = resolveVar(name, c, d);
    if (v === null) {
      const label = c.vars_def[name]?.label || name;
      if (!missing.includes(label)) missing.push(label);
      parts.push({ text: `[${label}]`, missing: true });
      return `[${label}]`;
    }
    parts.push({ text: v });
    return v;
  });
  parts.push({ text: c.text.slice(last) });
  if (!c.text.trim()) missing.push("clause text");
  return { text, missing, parts };
}

export function varNames(text: string): string[] {
  const out: string[] = [];
  for (const m of text.matchAll(VAR_RE)) if (!out.includes(m[1])) out.push(m[1]);
  return out;
}
