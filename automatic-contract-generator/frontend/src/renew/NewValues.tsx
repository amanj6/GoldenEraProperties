import { useEffect, useState } from "react";
import { api } from "../api";
import { errorText } from "../components/ui";
import { formatAED, formatDate } from "../format";
import { useWizard } from "../wizard/ctx";
import FieldInput from "../wizard/FieldInput";
import { MoneyCell } from "../wizard/StepTerms";
import { suggestEndDate } from "../wizard/termHelpers";

export interface RenewalRow {
  key: string;
  label: string;
  kind: "date" | "money";
  old: any;
  new: any;
  source: string | null;
}
export interface Literal {
  key: string;
  label: string;
  found: string;
  where: string;
  target: string;
  section: string;
  excerpt: string;
}
export interface RenewalSummary {
  revision: number;
  original_title: string | null;
  original: { id: string; exists: boolean; title: string | null };
  rows: RenewalRow[];
  literal: Literal[];
}

export const RENEWAL_KEYS = ["contract_date", "start_date", "end_date", "annual_rent", "contract_value", "security_deposit", "payment_mode", "q-admin_charge"];

export function showOld(r: { kind: string; old: any }): string {
  if (r.old === null || r.old === undefined || r.old === "") return "not filled in";
  return r.kind === "date" ? formatDate(r.old) : formatAED(r.old);
}

/** The server's renewal summary for the saved version; reloads when the draft is saved. */
export function useRenewal() {
  const { draft, server } = useWizard();
  const [s, setS] = useState<RenewalSummary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api
      .get(`/api/drafts/${draft.id}/renewal`)
      .then((r) => live && (setS(r), setErr(null)))
      .catch((e) => live && setErr(errorText(e)));
    return () => {
      live = false;
    };
  }, [draft.id, server.revision]);
  return { s, err };
}

export function OriginalLine({ s }: { s: RenewalSummary }) {
  return (
    <p className="small muted" style={{ marginTop: 0 }}>
      Renewal of{" "}
      {s.original.exists ? <a href={`#/draft/${s.original.id}/review`}>{s.original.title}</a> : <span>{s.original_title} (original deleted)</span>}. The original is
      not changed.
    </p>
  );
}

/** Wording that mentions last year's dates or amounts as typed text: listed, never changed automatically. */
export function LiteralList({ items, quick }: { items: Literal[]; quick: boolean }) {
  const { goTarget } = useWizard();
  if (!items.length) return null;
  return (
    <section className="card" aria-label="Please check">
      <h2>Please check</h2>
      <p className="small muted" style={{ marginTop: 0 }}>
        These mention last year's {items.some((i) => i.key.includes("date")) ? "dates or amounts" : "amounts"} as typed text, so they are not changed
        automatically. Nothing is changed unless you edit it.
      </p>
      <ul className="literal-list">
        {items.map((x, i) => (
          <li key={i}>
            <div>
              <strong>{x.where}</strong> · {x.label} “{x.found}”
            </div>
            <div className="small mono excerpt">{x.excerpt}</div>
            {x.target === "q-wording" && quick ? (
              <div className="small muted">Part of the addendum wording copied from the original. It prints as it is.</div>
            ) : (
              <button className="small" onClick={() => goTarget(x.section, x.target)}>
                Open to edit
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function NewValues() {
  const { draft, update, setField, goStep } = useWizard();
  const { s, err } = useRenewal();
  const quick = draft.data.flow === "quick";
  const f = draft.data.fields;
  const endSuggestion = suggestEndDate(f.start_date?.v || "");

  if (err) return <div className="notice bad">{err}</div>;
  if (!s) return <p className="muted">Loading…</p>;
  const old = Object.fromEntries(s.rows.map((r) => [r.key, r]));
  const was = (key: string) => (old[key] ? <div className="was">Was: {showOld(old[key])}</div> : null);

  return (
    <div>
      <OriginalLine s={s} />
      <section className="card">
        <h2>New dates</h2>
        <div className="grid3">
          <div>
            <FieldInput fkey="contract_date" />
            {was("contract_date")}
          </div>
          <div>
            <FieldInput fkey="start_date" />
            {was("start_date")}
          </div>
          <div>
            <FieldInput fkey="end_date" />
            {was("end_date")}
            {endSuggestion && endSuggestion !== f.end_date?.v && (
              <button className="small ghost suggest-chip" onClick={() => setField("end_date", endSuggestion)}>
                Use {formatDate(endSuggestion)} (one year less a day)
              </button>
            )}
          </div>
        </div>
      </section>
      <section className="card">
        <h2>New amounts</h2>
        <div className="grid3">
          <div>
            <FieldInput fkey="annual_rent" />
            {was("annual_rent")}
          </div>
          <div>
            <FieldInput fkey="contract_value" />
            {was("contract_value")}
          </div>
          <div>
            <FieldInput fkey="security_deposit" help={quick ? "One value: page 1 and addendum clause 1." : undefined} />
            {was("security_deposit")}
          </div>
          {quick && old["admin_charge"] && (
            <label className="field" data-target="q-admin_charge">
              <span className="lbl">Admin charge at yearly renewal</span>
              <MoneyCell
                value={draft.data.quick?.admin_charge ?? null}
                onChange={(v) => update((d) => void (d.quick!.admin_charge = v))}
                label="Admin charge at yearly renewal"
              />
              {was("admin_charge")}
            </label>
          )}
        </div>
        <hr />
        <FieldInput fkey="payment_mode" help="Printed exactly as shown. Change it only if the payment method changes." />
      </section>

      <LiteralList items={s.literal} quick={quick} />

      <details className="card">
        <summary>Change another detail (optional)</summary>
        <p className="small muted">Everything else is copied from the original. Open a section only if something else changed, such as a phone number.</p>
        <div className="row wrap">
          {(quick
            ? [
                ["details", "Owner, tenant and property"],
                ["addendum", "Addendum"],
              ]
            : [
                ["parties", "People"],
                ["property", "Property"],
                ["terms", "Payment"],
                ["addendum", "Additional terms"],
              ]
          ).map(([k, l]) => (
            <button key={k} className="small" onClick={() => goStep(k as any)}>
              {l}
            </button>
          ))}
        </div>
      </details>
    </div>
  );
}
