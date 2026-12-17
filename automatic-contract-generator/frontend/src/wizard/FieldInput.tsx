import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { errorText, OverwriteList, useConfirm, useToast } from "../components/ui";
import { formatDate, formatMoneyInput, formatValue, hasArabic, parseMoney } from "../format";
import { ID_DOC_LABEL, otherIdCheck } from "../components/IdType";
import { FIELD, type DraftData, type Suggestion } from "../types";
import { useWizard } from "./ctx";

/** The ID-number field means a passport / foreign ID when the draft says so. */
export function isOtherId(d: DraftData, key: string): boolean {
  const f = FIELD[key];
  return f?.kind === "eid" && !!f.role && (d.parties as any)[`${f.role}_id_type`] === "other";
}

export function fieldLabel(d: DraftData, key: string): string {
  const f = FIELD[key];
  if (isOtherId(d, key)) return `${f.role === "lessor" ? "Lessor" : "Tenant"}'s passport / ID no.`;
  return f.label;
}

export function clientCheck(key: string, v: any, otherId = false): string | null {
  if (v === null || v === undefined || v === "") return null;
  const f = FIELD[key];
  if (typeof v === "string" && hasArabic(v))
    return "Arabic text can't be printed into the form yet. Enter the English version exactly as on the document.";
  if (f.kind === "eid" && otherId) return otherIdCheck(String(v));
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
  // Manual entries and copies from a saved person or property need no label on every field: the
  // section already says where they came from. Document readings keep theirs, for checking.
  if (src.type === "manual" || src.type === "profile" || src.type === "property") return null;
  if (src.type === "renewal") return <div className="src">{src.label || "Same as last year"}. Change it if needed.</div>;
  if (src.type === "suggested") return <div className="src">{src.label || "Suggested"}. Change it if needed.</div>;
  const unsure = typeof src.confidence === "number" && src.confidence < 0.75;
  return (
    <div className="src">
      From {src.label}
      {src.page ? `, page ${src.page}` : ""}
      {src.read ? ` (${src.read})` : ""}
      {unsure && (
        <>
          {" · "}
          <span className="badge warn">check this</span>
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
      toast({ text: `${FIELD[s.field].label} filled in from the document.` });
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
  const dismiss = () =>
    update((d) => {
      d.suggestions = d.suggestions.map((x) => (x.id === s.id ? { ...x, status: "rejected" } : x));
    });
  const edited = f.kind === "money" ? parseMoney(val) : val;
  return (
    <div className={"sugg" + (s.low_confidence ? " low" : "") + (conflict ? " conflict" : "")}>
      <div className="row between small">
        <strong>{s.id_type === "other" ? `${f.role === "lessor" ? "Lessor" : "Tenant"}'s passport / ID no.` : f.label}</strong>
        <span className="row" style={{ gap: 4 }}>
          {s.unreadable ? <span className="badge bad">couldn't read</span> : s.low_confidence ? <span className="badge warn">check carefully</span> : null}
          {conflict && <span className="badge bad">conflict</span>}
          {s.status === "accepted" && <span className="badge ok">in use</span>}
        </span>
      </div>
      <div className="src">
        {s.where ? `${s.where}. ` : ""}
        {s.source}, page {s.page} · {s.read || (s.method === "pdf-text" ? "digital text" : "photo or scan")}
      </div>
      {s.id_type === "other" && (
        <div className="src">
          <strong>
            {ID_DOC_LABEL[s.id_doc || "passport"]}
            {s.id_country ? ` · ${s.id_country}` : ""}
          </strong>{" "}
          (using it also sets the ID document to “Passport or ID from another country”)
        </div>
      )}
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
  const { draft, server, setField } = useWizard();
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
  const err = moneyErr ? "Enter an amount like 85,000 or 85000.50" : clientCheck(fkey, v, isOtherId(draft.data, fkey)) || serverErr;
  const pending = draft.data.suggestions.filter((s) => s.field === fkey && s.status === "pending");
  const values = new Set(pending.map((s) => JSON.stringify(s.value)));
  if (v !== null && v !== "") values.add(JSON.stringify(v));
  const conflict = values.size > 1;
  const id = `f-${fkey}`;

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
        placeholder={isOtherId(draft.data, fkey) ? "e.g. N1234567" : f.placeholder}
        value={v ?? ""}
        onChange={(e) => setField(fkey, e.target.value === "" ? null : e.target.value)}
      />
    );
  }
  return (
    <div className="field">
      <label className="lbl" htmlFor={id}>
        {label || fieldLabel(draft.data, fkey)}
        {conflict && <span className="badge bad">documents disagree</span>}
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
