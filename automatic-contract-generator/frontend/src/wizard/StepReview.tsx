import { useEffect, useState } from "react";
import { api } from "../api";
import { renderClause } from "../clauses";
import { errorText, useToast } from "../components/ui";
import { formatValue } from "../format";
import { FIELD, FIELDS, SECTION_LABEL, SECTION_STEP, type Issues } from "../types";
import { useWizard } from "./ctx";
import { SourceTag } from "./FieldInput";

export function useCheck() {
  const { draft, server } = useWizard();
  const [check, setCheck] = useState<Issues | null>(null);
  useEffect(() => {
    let live = true;
    api
      .get(`/api/drafts/${draft.id}/check`)
      .then((c) => live && setCheck(c))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [draft.id, server.revision]);
  return check;
}

function relevant(data: any, key: string) {
  const f = FIELD[key];
  if (f.companyOnly && f.role && f.role !== "owner") return data.parties[`${f.role}_kind`] === "company";
  return true;
}

export default function StepReview() {
  const { draft, server, action, goStep, setField, isConfirmed } = useWizard();
  const toast = useToast();
  const check = useCheck();
  const d = draft.data;

  const doConfirm = async (body: any, ok: string) => {
    try {
      await action((revision, id) => api.post(`/api/drafts/${id}/confirm`, { revision, ...body }));
      toast({ text: ok });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  };

  const iss = check || server.issues;
  const openCount = iss.missing.length + iss.unconfirmed.length + iss.invalid.length + iss.clauses.length + (check?.fit?.length || 0);

  const section = (sec: "parties" | "property" | "terms") => {
    const reviewed = server.status.sections[sec] && JSON.stringify(draft.data) === JSON.stringify(server.data);
    const fields = FIELDS.filter((f) => f.section === sec && relevant(d, f.key));
    return (
      <div className="card" key={sec}>
        <div className="row between">
          <h2 style={{ margin: 0 }}>{SECTION_LABEL[sec]}</h2>
          <div className="row">
            {reviewed ? <span className="badge ok">✓ section reviewed</span> : <span className="badge warn">not reviewed</span>}
            <button className="small" onClick={() => goStep(SECTION_STEP[sec])}>
              Edit
            </button>
          </div>
        </div>
        {sec === "parties" && (
          <p className="small muted">
            Lessor same as owner:{" "}
            <strong>{d.parties.lessor_same_as_owner === null ? "not answered" : d.parties.lessor_same_as_owner ? "yes" : "no"}</strong> · Lessor is{" "}
            {d.parties.lessor_kind === "company" ? "a company" : "an individual"} · Tenant is {d.parties.tenant_kind === "company" ? "a company" : "an individual"}
          </p>
        )}
        {sec === "property" && (
          <p className="small muted">
            Furnishing: <strong>{d.property.furnishing === "unknown" ? "not confirmed" : d.property.furnishing.replace("_", " ")}</strong>
            {d.property.utilities.length ? ` · ${d.property.utilities.length} utilities listed` : ""}
            {d.property.keys.length ? ` · ${d.property.keys.length} key/device rows` : ""}
          </p>
        )}
        {fields.map((f) => {
          const v = d.fields[f.key]?.v;
          const filled = v !== null && v !== undefined && v !== "";
          const conf = isConfirmed(f.key);
          const invalid = iss.invalid.find((x) => x.field === f.key);
          const missingReq = iss.missing.find((x) => x.field === f.key);
          const fit = check?.fit?.find((x) => x.field === f.key);
          return (
            <div className="review-field" key={f.key}>
              <div className="small">{f.label}</div>
              <div className="rv">
                {filled ? <strong>{formatValue(f.kind, v)}</strong> : <span className={missingReq ? "missing" : "muted"}>{missingReq ? "Missing" : "Blank (prints blank)"}</span>}
                <SourceTag fkey={f.key} />
                {invalid && <div className="err">{invalid.message}</div>}
                {fit && <div className="err">{fit.message}</div>}
              </div>
              <div>
                {filled &&
                  (conf ? (
                    <button className="small ghost" onClick={() => doConfirm({ fields: [f.key], unconfirm: true }, "Marked unconfirmed.")} title="Undo confirmation">
                      <span className="badge ok">✓ confirmed</span>
                    </button>
                  ) : (
                    <button className="small" onClick={() => doConfirm({ fields: [f.key] }, `${f.label} confirmed.`)} disabled={!!invalid}>
                      Confirm
                    </button>
                  ))}
              </div>
            </div>
          );
        })}
        {sec === "terms" && (
          <p className="small muted">
            Payment option chosen: {d.payment.method ? d.payment.method.replace("_", " ") : "none"}
            {d.payment.schedule.length ? ` · schedule of ${d.payment.schedule.length} payment(s)${d.payment.schedule_in_addendum ? " (in addendum)" : " (not printed)"}` : ""}
          </p>
        )}
        {!reviewed && (
          <div className="row end" style={{ marginTop: 10 }}>
            <button className="primary" onClick={() => doConfirm({ section: sec }, `${SECTION_LABEL[sec]} reviewed and confirmed.`)}>
              I've checked these. Confirm {SECTION_LABEL[sec].toLowerCase()}
            </button>
          </div>
        )}
      </div>
    );
  };

  const included = d.clauses.filter((c) => c.included);
  const addReviewed = server.status.sections.addendum && JSON.stringify(draft.data) === JSON.stringify(server.data);

  return (
    <div>
      <div className={"notice " + (iss.complete && !check?.fit?.length ? "ok" : "warn")}>
        {iss.complete && !check?.fit?.length ? (
          <>
            <strong>Everything is confirmed.</strong> Go to Export to preview and download.
          </>
        ) : (
          <>
            <strong>{openCount} thing(s) to finish</strong> before a final export. You can still save, or export a clearly marked incomplete draft.
          </>
        )}
      </div>

      {iss.conflicts.length > 0 && (
        <div className="card">
          <h2>Conflicting values</h2>
          <p className="small muted">The documents and the draft disagree. Choose the right value; nothing has been replaced automatically.</p>
          {iss.conflicts.map((c) => (
            <div key={c.field} style={{ marginBottom: 10 }}>
              <strong>{c.label}</strong>
              <div className="row" style={{ marginTop: 6 }}>
                {c.values.map((v, i) => (
                  <button key={i} className={"small" + (JSON.stringify(v) === JSON.stringify(d.fields[c.field]?.v) ? " primary" : "")} onClick={() => setField(c.field, v)}>
                    {formatValue(FIELD[c.field].kind, v)}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      {(iss.missing.length > 0 || iss.sections_unreviewed.length > 0 || (check?.fit?.length ?? 0) > 0) && (
        <div className="card">
          <h2>Still needed</h2>
          <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
            {iss.missing.map((m) => (
              <li key={m.field}>
                {m.label}{" "}
                <button className="small ghost" onClick={() => goStep(SECTION_STEP[m.section])}>
                  Add
                </button>
              </li>
            ))}
            {check?.fit?.map((f) => (
              <li key={f.field} className="err">
                {f.message}
              </li>
            ))}
            {iss.sections_unreviewed.map((s) => (
              <li key={s}>Review and confirm: {SECTION_LABEL[s]}</li>
            ))}
          </ul>
        </div>
      )}

      {section("parties")}
      {section("property")}
      {section("terms")}

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Addendum</h2>
          <div className="row">
            {addReviewed ? <span className="badge ok">✓ section reviewed</span> : <span className="badge warn">not reviewed</span>}
            <button className="small" onClick={() => goStep("addendum")}>
              Edit
            </button>
          </div>
        </div>
        {included.length === 0 && !d.inventory.include && <p className="small muted">No addendum: no clauses or inventory included.</p>}
        <ol style={{ paddingLeft: 22 }}>
          {included.map((c) => {
            const r = renderClause(c, d);
            const prob = iss.clauses.find((x) => x.clause === c.id);
            return (
              <li key={c.id} style={{ marginBottom: 10 }}>
                <div className="small" style={{ whiteSpace: "pre-wrap" }}>{r.text}</div>
                <div className="row" style={{ gap: 4, marginTop: 4 }}>
                  {c.sensitive && <span className="badge gold">needs professional review</span>}
                  {prob ? <span className="badge bad">{prob.message}</span> : <span className="badge ok">✓ confirmed</span>}
                </div>
              </li>
            );
          })}
        </ol>
        {d.inventory.include && (
          <p className="small">
            Inventory: {d.inventory.items.length} item(s) {server.status.inventory ? <span className="badge ok">✓ confirmed</span> : <span className="badge warn">not confirmed</span>}
          </p>
        )}
        <p className="small muted">Page 3 box: {d.page3.mode === "note" ? "short “addendum attached” note" : d.page3.mode === "lines" ? "your own lines" : "blank"}</p>
        {!addReviewed && (
          <div className="row end">
            <button className="primary" onClick={() => doConfirm({ section: "addendum" }, "Addendum reviewed and confirmed.")}>
              I've read every included clause. Confirm addendum
            </button>
          </div>
        )}
      </div>

      {iss.warnings.length > 0 && (
        <div className="card">
          <h3>Please note</h3>
          <ul className="small" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.6 }}>
            {iss.warnings.map((w, i) => (
              <li key={i}>{w.message}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
