import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { errorText, OverwriteList, useConfirm, useToast } from "../components/ui";
import { formatDate, formatMoneyInput, formatValue, hasArabic, parseMoney } from "../format";
import { FIELD, type Suggestion } from "../types";
import { useWizard } from "./ctx";

export function clientCheck(key: string, v: any): string | null {
  if (v === null || v === undefined || v === "") return null;
  const f = FIELD[key];
  if (typeof v === "string" && hasArabic(v))
    return "Arabic text can't be printed into the form yet. Enter the English version exactly as on the document.";
  if (f.kind === "eid" && String(v).replace(/\D/g, "").length !== 15) return "An Emirates ID has 15 digits (784-YYYY-NNNNNNN-N).";
  if (f.kind === "email" && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v)) return "That doesn't look like an email address.";
  if (f.kind === "phone" && !/^[+\d][\d\s\-()]{5,24}$/.test(v)) return "Use digits, spaces and an optional leading +.";
  if (f.kind === "area" && !/^\d+([.,]\d+)?$/.test(String(v).trim())) return "Area must be a number, e.g. 85.47";
  return null;
}

export function SourceTag({ fkey }: { fkey: string }) {
  const { draft } = useWizard();
  const src = draft.data.fields[fkey]?.src;
  const v = draft.data.fields[fkey]?.v;
  if (!src || v === null || v === undefined || v === "") return null;
  if (src.type === "manual") return null;
  const conf = typeof src.confidence === "number" ? Math.round(src.confidence * 100) : null;
  return (
    <div className="src">
      From {src.label}
      {src.page ? `, page ${src.page}` : ""}
      {conf !== null && (
        <>
          {" · "}
          <span className={conf < 75 ? "badge warn" : "badge"}>{conf < 75 ? `low confidence ${conf}%` : `${conf}% confidence`}</span>
        </>
      )}
      {src.edited ? " · edited by you" : ""}
    </div>
  );
}

export function useAcceptSuggestion() {
  const { action } = useWizard();
  const confirm = useConfirm();
  const toast = useToast();
  return async (s: Suggestion, edited?: any) => {
    const run = (overwrite: boolean) =>
      action((revision, id) => api.post(`/api/drafts/${id}/suggestions/${s.id}/accept`, { revision, value: edited ?? null, overwrite }));
    try {
      await run(false);
      toast({ text: `${FIELD[s.field].label} filled in. Check it in Review.` });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.detail?.overwrites) {
        const ok = await confirm({
          title: "Replace what's already there?",
          body: (
            <>
              <OverwriteList items={e.detail.overwrites} />
              <p className="small muted">Only replace it if the document is the right source.</p>
            </>
          ),
          confirmLabel: "Replace",
        });
        if (ok) await run(true).catch((x) => toast({ text: errorText(x), bad: true }));
      } else toast({ text: errorText(e), bad: true });
    }
  };
}

export function SuggestionCard({ s, conflict }: { s: Suggestion; conflict?: boolean }) {
  const { update } = useWizard();
  const accept = useAcceptSuggestion();
  const f = FIELD[s.field];
  const [val, setVal] = useState<string>(f.kind === "money" ? formatMoneyInput(s.value) : s.value ?? "");
  const conf = Math.round(s.confidence * 100);
  const dismiss = () =>
    update((d) => {
      d.suggestions = d.suggestions.map((x) => (x.id === s.id ? { ...x, status: "rejected" } : x));
    });
  const edited = f.kind === "money" ? parseMoney(val) : val;
  return (
    <div className={"sugg" + (s.low_confidence ? " low" : "") + (conflict ? " conflict" : "")}>
      <div className="row between small">
        <strong>{f.label}</strong>
        <span className="row" style={{ gap: 4 }}>
          {s.unreadable ? <span className="badge bad">unreadable</span> : s.low_confidence ? <span className="badge warn">low confidence {conf}%</span> : <span className="badge">{conf}%</span>}
          {conflict && <span className="badge bad">conflict</span>}
          {s.status === "accepted" && <span className="badge ok">in use</span>}
        </span>
      </div>
      <div className="src">
        {s.source}, page {s.page} · {s.method === "pdf-text" ? "digital text" : "photo/scan OCR"}
      </div>
      {s.snippet && <div className="src mono">“{s.snippet}”</div>}
      {s.note && <div className="src">{s.note}</div>}
      {f.kind === "date" ? (
        <input type="date" value={val} onChange={(e) => setVal(e.target.value)} style={{ marginTop: 6 }} />
      ) : (
        <input value={val} onChange={(e) => setVal(e.target.value)} style={{ marginTop: 6 }} placeholder={s.unreadable ? "Type the value from the document" : ""} />
      )}
      {f.kind === "date" && val && <div className="help">{formatDate(val)}</div>}
      {edited === "invalid" && <div className="err">Enter an amount like 85,000</div>}
      <div className="row" style={{ marginTop: 8 }}>
        <button
          className="small primary"
          disabled={!val || edited === "invalid"}
          onClick={() => accept(s, edited !== s.value ? edited : undefined)}
        >
          Use this
        </button>
        <button className="small" onClick={dismiss}>
          Dismiss
        </button>
      </div>
    </div>
  );
}

export default function FieldInput({
  fkey,
  label,
  disabled,
  help,
}: {
  fkey: string;
  label?: string;
  disabled?: boolean;
  help?: string;
}) {
  const { draft, server, setField, isConfirmed } = useWizard();
  const f = FIELD[fkey];
  const v = draft.data.fields[fkey]?.v ?? null;
  const [moneyText, setMoneyText] = useState(f.kind === "money" ? formatMoneyInput(v) : "");
  const [moneyErr, setMoneyErr] = useState(false);
  useEffect(() => {
    if (f.kind === "money") {
      const parsed = parseMoney(moneyText);
      if (parsed !== v) setMoneyText(formatMoneyInput(v));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [v]);
  const serverErr = server.issues.invalid.find((i) => i.field === fkey && server.data.fields[fkey]?.v === v)?.message;
  const err = moneyErr ? "Enter an amount like 85,000 or 85000.50" : clientCheck(fkey, v) || serverErr;
  const pending = draft.data.suggestions.filter((s) => s.field === fkey && s.status === "pending");
  const values = new Set(pending.map((s) => JSON.stringify(s.value)));
  if (v !== null && v !== "") values.add(JSON.stringify(v));
  const conflict = values.size > 1;
  const id = `f-${fkey}`;
  const filled = v !== null && v !== "";

  let input;
  if (f.kind === "money") {
    input = (
      <input
        id={id}
        type="text"
        inputMode="decimal"
        disabled={disabled}
        className={err ? "invalid" : ""}
        value={moneyText}
        placeholder="AED"
        onChange={(e) => {
          setMoneyText(e.target.value);
          const p = parseMoney(e.target.value);
          setMoneyErr(p === "invalid");
          if (p !== "invalid") setField(fkey, p);
        }}
        onBlur={() => !moneyErr && setMoneyText(formatMoneyInput(v))}
      />
    );
  } else if (f.kind === "date") {
    input = <input id={id} type="date" disabled={disabled} value={v || ""} onChange={(e) => setField(fkey, e.target.value || null)} />;
  } else {
    input = (
      <input
        id={id}
        type={f.kind === "email" ? "email" : f.kind === "phone" ? "tel" : "text"}
        inputMode={f.kind === "eid" || f.kind === "digits" ? "text" : f.kind === "area" ? "decimal" : undefined}
        autoComplete="off"
        disabled={disabled}
        className={err ? "invalid" : ""}
        placeholder={f.placeholder}
        value={v ?? ""}
        onChange={(e) => setField(fkey, e.target.value === "" ? null : e.target.value)}
      />
    );
  }
  return (
    <div className="field">
      <label className="lbl" htmlFor={id}>
        {label || f.label}
        {filled && (isConfirmed(fkey) ? <span className="badge ok">✓ confirmed</span> : <span className="badge">not confirmed</span>)}
        {conflict && <span className="badge bad">conflicting values</span>}
      </label>
      {input}
      {f.kind === "date" && v && <div className="help">{formatDate(v)}</div>}
      {f.kind === "money" && v !== null && !moneyErr && <div className="help">Prints as {formatValue("money", v)}</div>}
      {(help || f.hint) && <div className="help">{help || f.hint}</div>}
      {err && <div className="err">{err}</div>}
      <SourceTag fkey={fkey} />
      {pending.map((s) => (
        <SuggestionCard key={s.id} s={s} conflict={conflict} />
      ))}
    </div>
  );
}
