// Suggestions for the Dates & rent step. Each one is only shown; nothing is filled in until
// the user presses the button, and every result stays editable.

function parts(iso: string): [number, number, number] | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  return m ? [Number(m[1]), Number(m[2]) - 1, Number(m[3])] : null;
}

function iso(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function daysInMonth(y: number, m: number): number {
  return new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
}

/** One year less a day: 01/02/2027 → 31/01/2028; 29/02/2028 → 28/02/2029; 01/03/2027 → 29/02/2028. */
export function suggestEndDate(start: string): string | null {
  const p = parts(start);
  if (!p) return null;
  const [y, m, d] = p;
  // Same day next year (29 Feb rolls to 1 Mar in a non-leap year), then one day back.
  const next = new Date(Date.UTC(y + 1, m, d));
  next.setUTCDate(next.getUTCDate() - 1);
  return iso(next);
}

/** Add whole months, keeping the day but never running past the end of a short month. */
export function addMonths(start: string, months: number): string | null {
  const p = parts(start);
  if (!p) return null;
  const [y, m, d] = p;
  const total = m + months;
  const ny = y + Math.floor(total / 12);
  const nm = ((total % 12) + 12) % 12;
  return iso(new Date(Date.UTC(ny, nm, Math.min(d, daysInMonth(ny, nm)))));
}

export interface ChequeRow {
  date: string;
  amount: number | null;
  note: string;
}

/**
 * Equal cheques in fils (1/100 dirham). Any remainder that can't be split evenly goes on the
 * first cheque, so the rows always add up exactly to the total.
 */
export function splitCheques(totalFils: number, count: number, firstDate: string, intervalMonths: number): ChequeRow[] {
  if (!Number.isInteger(totalFils) || totalFils <= 0 || !Number.isInteger(count) || count < 1 || count > 24) return [];
  const each = Math.floor(totalFils / count);
  const rest = totalFils - each * count;
  return Array.from({ length: count }, (_, i) => ({
    date: (firstDate && addMonths(firstDate, i * intervalMonths)) || "",
    amount: i === 0 ? each + rest : each,
    note: `Cheque ${i + 1} of ${count}`,
  }));
}

/** A sensible gap between cheques for a one-year tenancy, if there is an obvious one. */
export function defaultInterval(count: number): number {
  return [1, 2, 3, 4, 6, 12].includes(count) ? 12 / count : 1;
}
