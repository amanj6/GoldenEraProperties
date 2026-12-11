// Money is stored as integer fils; dates as ISO YYYY-MM-DD; shown as DD/MM/YYYY.

export function parseMoney(raw: string): number | null | "invalid" {
  const s = raw.replace(/aed/i, "").replace(/,/g, "").trim();
  if (s === "") return null;
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return "invalid";
  const [whole, frac = ""] = s.split(".");
  return Number(whole) * 100 + Number((frac + "00").slice(0, 2));
}

export function formatMoneyInput(fils: number | null | undefined): string {
  if (fils === null || fils === undefined) return "";
  const whole = Math.floor(fils / 100);
  const part = fils % 100;
  return whole.toLocaleString("en-US") + (part ? "." + String(part).padStart(2, "0") : "");
}

export function formatAED(fils: number | null | undefined): string {
  if (fils === null || fils === undefined) return "";
  return "AED " + formatMoneyInput(fils);
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
}

export function todayISO(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function formatValue(kind: string, v: any): string {
  if (v === null || v === undefined || v === "") return "";
  if (kind === "money") return formatAED(v);
  if (kind === "date") return formatDate(v);
  if (kind === "usage") return String(v).charAt(0).toUpperCase() + String(v).slice(1);
  if (kind === "area") return `${v} sq m`;
  return String(v);
}

/** Server times are UTC; SQLite returns them without an offset, so add one before parsing. */
export function parseServerTime(iso: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
}

export function timeAgo(iso: string): string {
  const t = parseServerTime(iso).getTime();
  const s = Math.round((Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return parseServerTime(iso).toLocaleDateString("en-GB");
}

export function hasArabic(s: string): boolean {
  return /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]/.test(s);
}
