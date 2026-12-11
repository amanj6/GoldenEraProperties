import { useState } from "react";
import { Choice } from "../components/ui";
import { formatAED, formatMoneyInput, parseMoney, todayISO } from "../format";
import { useWizard } from "./ctx";
import FieldInput from "./FieldInput";

function paymentText(p: any): string | null {
  if (p.method === "cheques") return p.cheque_count ? `${p.cheque_count} cheque${Number(p.cheque_count) === 1 ? "" : "s"}` : null;
  if (p.method === "bank_transfer") return "Bank transfer";
  if (p.method === "cash") return "Cash";
  if (p.method === "custom") return p.custom_text?.trim() || null;
  return null;
}

function MoneyCell({ value, onChange }: { value: number | null; onChange: (v: number | null) => void }) {
  const [t, setT] = useState(formatMoneyInput(value));
  const p = parseMoney(t);
  return (
    <input
      aria-label="Amount"
      inputMode="decimal"
      placeholder="AED"
      className={p === "invalid" ? "invalid" : ""}
      value={t}
      onChange={(e) => {
        setT(e.target.value);
        const v = parseMoney(e.target.value);
        if (v !== "invalid") onChange(v);
      }}
    />
  );
}

export default function StepTerms() {
  const { draft, update, setField } = useWizard();
  const f = draft.data.fields;
  const pay = draft.data.payment;
  const rent = f.annual_rent?.v;
  const value = f.contract_value?.v;

  const setPay = (patch: any) =>
    update((d) => {
      Object.assign(d.payment, patch);
      const text = paymentText(d.payment);
      d.fields.payment_mode = { v: text, src: { type: "manual", label: "Payment options" } };
    });

  const scheduleTotal = pay.schedule.reduce((n, r) => n + (typeof r.amount === "number" ? r.amount : 0), 0);

  return (
    <div>
      <div className="card">
        <h2>Dates</h2>
        <div className="grid3">
          <div>
            <FieldInput fkey="contract_date" />
            {!f.contract_date?.v && (
              <button className="small ghost" onClick={() => setField("contract_date", todayISO())}>
                Use today's date
              </button>
            )}
          </div>
          <FieldInput fkey="start_date" />
          <FieldInput fkey="end_date" />
        </div>
        <p className="small muted">The signature dates on the form and addendum are left blank for the parties to fill in.</p>
      </div>
      <div className="card">
        <h2>Amounts</h2>
        <p className="small muted" style={{ marginTop: 0 }}>
          Annual rent and contract value are separate figures. Neither is worked out from the other.
        </p>
        <div className="grid3">
          <FieldInput fkey="annual_rent" />
          <div>
            <FieldInput fkey="contract_value" />
            {typeof rent === "number" && rent !== value && (
              <button className="small ghost" onClick={() => setField("contract_value", rent)}>
                Suggestion: use the annual rent ({formatAED(rent)})
              </button>
            )}
          </div>
          <FieldInput fkey="security_deposit" />
        </div>
      </div>
      <div className="card stack">
        <h2>Mode of payment</h2>
        <Choice
          name="paym"
          value={pay.method}
          onChange={(v) => setPay({ method: v })}
          options={[
            { value: "cheques", label: "Cheques" },
            { value: "bank_transfer", label: "Bank transfer" },
            { value: "cash", label: "Cash" },
            { value: "custom", label: "Other wording" },
          ]}
        />
        {pay.method === "cheques" && (
          <label className="field" style={{ maxWidth: 220 }}>
            <span className="lbl">Number of cheques</span>
            <input
              type="text"
              inputMode="numeric"
              value={pay.cheque_count ?? ""}
              onChange={(e) => {
                const n = e.target.value.replace(/\D/g, "").slice(0, 2);
                setPay({ cheque_count: n ? Number(n) : null });
              }}
            />
          </label>
        )}
        {pay.method === "custom" && (
          <label className="field">
            <span className="lbl">Wording to print</span>
            <input value={pay.custom_text} maxLength={120} onChange={(e) => setPay({ custom_text: e.target.value })} />
          </label>
        )}
        <FieldInput fkey="payment_mode" help="This exact text is printed in “Mode of Payment”. It's set from the options above, and you can edit it." />
        <p className="small muted" style={{ margin: 0 }}>These are just options. They don't say which payment methods are allowed.</p>
        <details>
          <summary>Optional: cheque or payment schedule (supplementary)</summary>
          <p className="small muted">
            Kept with the draft for your reference. It's only added to the addendum if you tick the box below. Nothing is worked out for you.
          </p>
          {pay.schedule.map((r, i) => (
            <div key={i} className="erow" style={{ display: "grid", gridTemplateColumns: "1fr 1fr 2fr auto", gap: 8, marginBottom: 8 }}>
              <input type="date" aria-label="Date" value={r.date || ""} onChange={(e) => update((d) => void (d.payment.schedule[i].date = e.target.value))} />
              <MoneyCell value={r.amount} onChange={(v) => update((d) => void (d.payment.schedule[i].amount = v))} />
              <input aria-label="Note" placeholder="Note (e.g. cheque no.)" value={r.note || ""} onChange={(e) => update((d) => void (d.payment.schedule[i].note = e.target.value))} />
              <button className="small danger" aria-label="Remove" onClick={() => update((d) => void d.payment.schedule.splice(i, 1))}>
                ✕
              </button>
            </div>
          ))}
          <button className="small" onClick={() => update((d) => void d.payment.schedule.push({ date: "", amount: null, note: "" }))}>
            ＋ Add payment
          </button>
          {pay.schedule.length > 0 && (
            <p className="small">
              Schedule total: <strong>{formatAED(scheduleTotal)}</strong>
              {typeof value === "number" && scheduleTotal !== value && <span className="muted"> (differs from the contract value {formatAED(value)}; for your information only)</span>}
            </p>
          )}
          <label className="check">
            <input type="checkbox" checked={pay.schedule_in_addendum} onChange={(e) => update((d) => void (d.payment.schedule_in_addendum = e.target.checked))} />
            <span>Include this schedule in the addendum</span>
          </label>
        </details>
      </div>
    </div>
  );
}
