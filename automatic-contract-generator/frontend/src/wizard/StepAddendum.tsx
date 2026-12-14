import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { renderClause } from "../clauses";
import RowsEditor from "../components/RowsEditor";
import { Choice, errorText, Modal, useToast } from "../components/ui";
import { formatAED, formatDate, formatMoneyInput, parseMoney } from "../format";
import type { Clause, DraftData, VarDef } from "../types";
import { EXIT_WORKS, exitWorksText, joinList, keysText, SERVICES, setUtilities, UTILITY_VARS } from "./addendumHelpers";
import { useWizard } from "./ctx";

interface LibClause {
  key: string;
  title: string;
  text: string;
  original_text: string;
  group: string;
  sensitive: boolean;
}
interface Library {
  clauses: LibClause[];
  groups: Record<string, string>;
  packs: Record<string, { label: string; inventory: boolean; clauses: string[] }>;
}

const PACK_HELP: Record<string, string> = {
  furnished: "The usual terms for a furnished flat, including supplied items and an inventory.",
  unfurnished: "The usual terms for an unfurnished flat. You can still add an inventory of fixtures.",
  standard: "The set you saved as your standard, with your own wording.",
  empty: "No clauses. Add only what you need.",
};
// Clauses that are really a yes/no question for the deal.
const YES_NO: { key: string; q: string }[] = [
  { key: "early_termination", q: "Is there a penalty if the tenant leaves early?" },
  { key: "renewal_fee", q: "Is there a renewal administration charge?" },
  { key: "maintenance_threshold", q: "Is there a maintenance threshold (who pays repairs up to an amount)?" },
];
const HANDLED_VARS = new Set([...UTILITY_VARS, "exit_works", "access_items"]);

// ---------- small inputs ----------

function VarField({ def, value, onChange, id }: { def: VarDef; value: any; onChange: (v: any) => void; id: string }) {
  const [money, setMoney] = useState(def.kind === "money" ? formatMoneyInput(value) : "");
  if (def.kind === "choice")
    return (
      <select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
        <option value="">Choose…</option>
        {(def.options || []).map((o) =>
          typeof o === "string" ? (
            <option key={o} value={o}>
              {o}
            </option>
          ) : (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          )
        )}
      </select>
    );
  if (def.kind === "money") {
    const p = parseMoney(money);
    return (
      <input
        id={id}
        inputMode="decimal"
        placeholder="AED"
        className={p === "invalid" ? "invalid" : ""}
        value={money}
        onChange={(e) => {
          setMoney(e.target.value);
          const v = parseMoney(e.target.value);
          if (v !== "invalid") onChange(v);
        }}
      />
    );
  }
  if (def.kind === "date") return <input id={id} type="date" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)} />;
  if (def.multiline) return <textarea id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} />;
  return <input id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} />;
}

// ---------- the addendum preview (laptop: beside the editor; phone: below) ----------

function AddendumPreview({ d }: { d: DraftData }) {
  const f = (k: string) => d.fields[k]?.v;
  const included = d.clauses.filter((c) => c.included);
  const inv = d.inventory.include ? d.inventory.items.filter((i) => (i.item || "").trim()) : [];
  const sched = d.payment.schedule_in_addendum ? d.payment.schedule.filter((s) => s.date || s.amount) : [];
  const unit = [f("property_no") && `Unit ${f("property_no")}`, f("building_name"), f("location")].filter(Boolean).join(", ") || "[property not entered]";
  if (!included.length && !inv.length && !sched.length) return <p className="muted small">No addendum yet. Choose a starting set or add clauses.</p>;
  return (
    <div className="paper" aria-label="Addendum preview">
      <div className="paper-title">ADDENDUM TO TENANCY CONTRACT</div>
      <div className="paper-meta">
        Property: {unit}
        <br />
        Tenancy period: {formatDate(f("start_date")) || "[start date]"} to {formatDate(f("end_date")) || "[end date]"}
        <br />
        Lessor: {f("lessor_name") || "[not entered]"} · Tenant: {f("tenant_name") || "[not entered]"}
      </div>
      <ol className="paper-clauses">
        {included.map((c) => (
          <li key={c.id}>
            {renderClause(c, d).parts.map((p, i) => (
              <span key={i} className={p.missing ? "missing" : undefined}>
                {p.text}
              </span>
            ))}
          </li>
        ))}
      </ol>
      {sched.length > 0 && (
        <>
          <div className="paper-h">Payment schedule</div>
          <table className="paper-table">
            <tbody>
              {sched.map((s, i) => (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>{formatDate(s.date)}</td>
                  <td>{typeof s.amount === "number" ? formatAED(s.amount) : ""}</td>
                  <td>{s.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {inv.length > 0 && (
        <>
          <div className="paper-h">Inventory</div>
          <table className="paper-table">
            <tbody>
              {inv.map((it, i) => (
                <tr key={it.id || i}>
                  <td>{i + 1}</td>
                  <td>{it.item}</td>
                  <td>{it.qty}</td>
                  <td>{it.condition}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {d.inventory.include && d.property.handover_notes?.trim() && (
        <>
          <div className="paper-h">Condition notes</div>
          <p>{d.property.handover_notes}</p>
        </>
      )}
      <div className="paper-sign">Tenant signature ________ Date ____ · Lessor's signature ________ Date ____</div>
    </div>
  );
}

// ---------- the step ----------

export default function StepAddendum() {
  const { draft, update, action, flush } = useWizard();
  const toast = useToast();
  const [lib, setLib] = useState<Library | null>(null);
  const [standard, setStandard] = useState<any>(null);
  const [saved, setSaved] = useState<any[]>([]);
  const [choosing, setChoosing] = useState(false);
  const [compare, setCompare] = useState<Clause | null>(null);
  const [adding, setAdding] = useState("");
  const [pdfPages, setPdfPages] = useState<string[] | null>(null);
  const d = draft.data;

  useEffect(() => {
    api.get("/api/clause-library").then(setLib).catch(() => {});
    api.get("/api/addendum-standard").then((r) => setStandard(r.standard)).catch(() => {});
    api.get("/api/saved-clauses").then(setSaved).catch(() => {});
  }, []);

  const libBy = useMemo(() => Object.fromEntries((lib?.clauses || []).map((c) => [c.key, c])), [lib]);
  const pack = d.addendum?.pack ?? null;
  const anyIncluded = d.clauses.some((c) => c.included);
  const showChooser = choosing || (!pack && !anyIncluded);
  const included = d.clauses.filter((c) => c.included);
  const excluded = d.clauses.filter((c) => !c.included);
  const furnished = d.property.furnishing === "furnished" || d.property.furnishing === "partly_furnished";

  // --- changes with an Undo ---
  function withUndo(text: string, fn: (x: DraftData) => void) {
    const before = JSON.parse(JSON.stringify({ clauses: d.clauses, inventory: d.inventory, addendum: d.addendum }));
    update(fn);
    toast({
      text,
      action: {
        label: "Undo",
        fn: () =>
          update((x) => {
            x.clauses = before.clauses;
            x.inventory = before.inventory;
            x.addendum = before.addendum;
          }),
      },
    });
  }
  const setIncluded = (c: Clause, on: boolean) =>
    on
      ? update((x) => void (x.clauses.find((y) => y.id === c.id)!.included = true))
      : withUndo(`“${c.title}” removed from this contract.`, (x) => void (x.clauses.find((y) => y.id === c.id)!.included = false));

  async function applyPack(p: string) {
    const before = d.clauses;
    const beforeAdd = d.addendum;
    const beforeInv = d.inventory;
    try {
      await action((revision, id) => api.post(`/api/drafts/${id}/addendum/pack`, { revision, pack: p }));
      setChoosing(false);
      toast({
        text: `Starting set applied: ${p === "standard" ? "your standard" : lib?.packs[p]?.label || p}.`,
        action: anyIncluded
          ? {
              label: "Undo",
              fn: () =>
                update((x) => {
                  x.clauses = before;
                  x.addendum = beforeAdd;
                  x.inventory = beforeInv;
                }),
            }
          : undefined,
      });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  async function saveStandard() {
    try {
      const r = await api.put("/api/addendum-standard", { clauses: d.clauses, inventory: d.inventory.include });
      setStandard(r.standard);
      toast({ text: "Saved as your standard. New contracts can start from it." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  // Questions: every blank in the included clauses, asked once even if several clauses use it.
  const questions = useMemo(() => {
    const out: { name: string; def: VarDef; clauses: Clause[] }[] = [];
    for (const c of included) {
      for (const [name, def] of Object.entries(c.vars_def)) {
        if (def.kind === "bound" || HANDLED_VARS.has(name)) continue;
        const q = out.find((x) => x.name === name);
        if (q) q.clauses.push(c);
        else out.push({ name, def, clauses: [c] });
      }
    }
    return out;
  }, [included]);
  const setVar = (name: string, v: any) =>
    update((x) => {
      for (const c of x.clauses) if (c.included && name in c.vars_def) c.vars = { ...c.vars, [name]: v };
    });
  const firstVal = (name: string) => included.find((c) => name in c.vars_def)?.vars[name];
  const uses = (name: string) => included.some((c) => name in c.vars_def);

  // Utilities checklist (the standard services plus any the user listed before).
  const utilRows = useMemo(() => {
    const rows = [...d.property.utilities];
    for (const s of SERVICES) if (!rows.some((r) => r.service.toLowerCase() === s.toLowerCase())) rows.push({ service: s, provider: "", responsible: "" });
    return rows;
  }, [d.property.utilities]);
  const setUtil = (service: string, patch: Partial<{ provider: string; responsible: string }>) =>
    update((x) => {
      const next = utilRows.map((r) => (r.service === service ? { ...r, ...patch } : r)).filter((r) => r.responsible || r.provider || !SERVICES.includes(r.service));
      setUtilities(x, next);
    });
  const exitChosen = EXIT_WORKS.filter((w) => String(firstVal("exit_works") || "").includes(w));
  const otherClause = d.clauses.find((c) => c.key === "other_conditions");

  async function exactPages() {
    try {
      await flush();
      const r = await api.post(`/api/drafts/${draft.id}/preview`, { allow_incomplete: true });
      setPdfPages(r.pages.slice(3));
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  if (!lib) return <p className="muted">Loading the clause library…</p>;

  const packOptions = [
    ...(standard ? [{ key: "standard", label: "My standard" }] : []),
    { key: "furnished", label: lib.packs.furnished.label },
    { key: "unfurnished", label: lib.packs.unfurnished.label },
    { key: "empty", label: lib.packs.empty.label },
  ];
  const suggested = furnished ? "furnished" : d.property.furnishing === "unfurnished" ? "unfurnished" : null;

  return (
    <div className="addendum-layout">
      <div className="addendum-main">
        <p className="notice info small">
          These terms are a plain-English drafting aid based on your earlier contracts, not legal advice. Have your standard set checked once by a Dubai lawyer
          before using it for real contracts.
        </p>

        {/* 1. Starting set */}
        <section className="card" data-target="pack">
          <h2>1. Starting set</h2>
          {showChooser ? (
            <>
              <div className="option-cards">
                {packOptions.map((p) => (
                  <button key={p.key} className={"option-card" + (p.key === suggested ? " suggested" : "")} onClick={() => applyPack(p.key)}>
                    <strong>{p.label}</strong>
                    <span className="small muted">
                      {PACK_HELP[p.key]}
                      {p.key !== "empty" && p.key !== "standard" ? ` ${lib.packs[p.key].clauses.length} clauses.` : ""}
                    </span>
                    {p.key === suggested && <span className="badge info">Matches the property</span>}
                  </button>
                ))}
              </div>
              {(pack || anyIncluded) && (
                <button className="small ghost" onClick={() => setChoosing(false)}>
                  Keep the current clauses
                </button>
              )}
            </>
          ) : (
            <div className="row between">
              <span>
                Started from: <strong>{pack === "standard" ? "My standard" : pack ? lib.packs[pack]?.label : "your own selection"}</strong>
              </span>
              <button className="small" onClick={() => setChoosing(true)}>
                Change
              </button>
            </div>
          )}
        </section>

        {!showChooser && (
          <>
            {/* 2. Questions */}
            <section className="card stack">
              <h2>2. Details for this deal</h2>
              {YES_NO.map(({ key, q }) => {
                const c = d.clauses.find((x) => x.key === key);
                if (!c) return null;
                return (
                  <div key={key} className="yesno" data-target={`clause:${c.id}`}>
                    <span>{q}</span>
                    <Choice
                      name={`yn-${key}`}
                      label={q}
                      value={c.included ? "yes" : "no"}
                      onChange={(v) => setIncluded(c, v === "yes")}
                      options={[
                        { value: "yes", label: "Yes" },
                        { value: "no", label: "No" },
                      ]}
                    />
                  </div>
                );
              })}

              {UTILITY_VARS.some(uses) && (
                <fieldset className="q-block">
                  <legend>Utilities: who pays?</legend>
                  <p className="help">Tick who pays each service. Only what you choose is written into the clauses about bills.</p>
                  {utilRows.map((r) => (
                    <div key={r.service} className="util-row">
                      <span className="util-name">{r.service}</span>
                      <Choice
                        name={`u-${r.service}`}
                        label={`${r.service}: who pays`}
                        value={r.responsible || "none"}
                        onChange={(v) => setUtil(r.service, { responsible: v === "none" ? "" : v })}
                        options={[
                          { value: "tenant", label: "Tenant" },
                          { value: "landlord", label: "Landlord" },
                          { value: "none", label: "Not applicable" },
                        ]}
                      />
                      <input
                        aria-label={`${r.service} provider (optional)`}
                        placeholder="Provider (optional)"
                        value={r.provider}
                        onChange={(e) => setUtil(r.service, { provider: e.target.value })}
                      />
                    </div>
                  ))}
                  {included
                    .filter((c) => UTILITY_VARS.some((n) => n in c.vars_def))
                    .map((c) =>
                      UTILITY_VARS.filter((n) => n in c.vars_def).map((n) => (
                        <label key={c.id + n} className="field" data-target={`clause:${c.id}`}>
                          <span className="lbl">
                            {c.vars_def[n].label} <span className="muted small">({c.title})</span>
                          </span>
                          <input value={c.vars[n] ?? ""} onChange={(e) => update((x) => void (x.clauses.find((y) => y.id === c.id)!.vars[n] = e.target.value))} />
                        </label>
                      ))
                    )}
                </fieldset>
              )}

              {uses("exit_works") && (
                <fieldset className="q-block">
                  <legend>When the tenant leaves, the tenant pays for…</legend>
                  <div className="checks">
                    {EXIT_WORKS.map((w) => (
                      <label key={w} className="check">
                        <input
                          type="checkbox"
                          checked={exitChosen.includes(w)}
                          onChange={(e) => setVar("exit_works", exitWorksText(e.target.checked ? [...exitChosen, w] : exitChosen.filter((x) => x !== w)) || null)}
                        />
                        <span>{w.replace(/^./, (ch) => ch.toUpperCase())}</span>
                      </label>
                    ))}
                  </div>
                  <label className="field">
                    <span className="lbl">As written in the clause (you can edit it)</span>
                    <input value={firstVal("exit_works") ?? ""} onChange={(e) => setVar("exit_works", e.target.value)} />
                  </label>
                </fieldset>
              )}

              {questions.map((q) => (
                <label key={q.name} className="field" data-target={`clause:${q.clauses[0].id}`}>
                  <span className="lbl">
                    {q.def.label} <span className="muted small">({joinList(q.clauses.map((c) => c.title))})</span>
                  </span>
                  <VarField id={`v-${q.name}`} def={q.def} value={firstVal(q.name)} onChange={(v) => setVar(q.name, v)} />
                  {q.def.hint && <div className="help">{q.def.hint}</div>}
                </label>
              ))}

              {/* Inventory, keys and condition */}
              <fieldset className="q-block" data-target="inventory">
                <legend>Inventory, keys and condition</legend>
                <label className="check">
                  <input type="checkbox" checked={d.inventory.include} onChange={(e) => update((x) => void (x.inventory.include = e.target.checked))} />
                  <span>
                    Include an inventory in the addendum
                    <div className="help">
                      {furnished ? "Suggested, because the unit is furnished." : "Optional. Useful for appliances and fixtures in an unfurnished unit too."}
                    </div>
                  </span>
                </label>
                {d.inventory.include && (
                  <RowsEditor
                    rows={d.inventory.items}
                    cols={[
                      { key: "item", label: "Item", placeholder: "e.g. Sofa, three-seat" },
                      { key: "qty", label: "Qty", type: "number" },
                      { key: "condition", label: "Condition", placeholder: "e.g. Good, light wear" },
                    ]}
                    onChange={(items) => update((x) => void (x.inventory.items = items))}
                    addLabel="Add item"
                    empty="No items yet. Add what is actually supplied."
                    blank={() => ({ id: Math.random().toString(36).slice(2, 10), item: "", qty: "", condition: "" })}
                  />
                )}
                <div className="lbl" style={{ marginTop: 10 }}>
                  Keys and access devices handed over
                </div>
                <RowsEditor
                  rows={d.property.keys}
                  cols={[
                    { key: "item", label: "Item", placeholder: "e.g. Parking remote" },
                    { key: "qty", label: "Qty", type: "number" },
                  ]}
                  onChange={(rows) => update((x) => void (x.property.keys = rows))}
                  addLabel="Add key or device"
                  empty="None listed."
                  blank={() => ({ item: "", qty: "" })}
                />
                {uses("access_items") && (
                  <label className="field">
                    <span className="lbl">Access items named in the keys clause</span>
                    <input value={firstVal("access_items") ?? ""} onChange={(e) => setVar("access_items", e.target.value)} />
                    {keysText(d.property.keys) && keysText(d.property.keys) !== firstVal("access_items") && (
                      <button className="small ghost" onClick={() => setVar("access_items", keysText(d.property.keys))}>
                        Use the list above: “{keysText(d.property.keys)}”
                      </button>
                    )}
                  </label>
                )}
                {d.inventory.include && (
                  <label className="field">
                    <span className="lbl">Condition notes (optional)</span>
                    <textarea value={d.property.handover_notes} onChange={(e) => update((x) => void (x.property.handover_notes = e.target.value))} />
                  </label>
                )}
              </fieldset>

              <label className="field" data-target={otherClause ? `clause:${otherClause.id}` : "other"}>
                <span className="lbl">Any other agreed conditions (optional)</span>
                <textarea
                  value={otherClause?.text ?? ""}
                  placeholder="Written exactly as you type it, as its own clause."
                  onChange={(e) =>
                    update((x) => {
                      const v = e.target.value;
                      const c = x.clauses.find((y) => y.key === "other_conditions");
                      if (c) {
                        if (v.trim()) c.text = v;
                        else x.clauses = x.clauses.filter((y) => y.key !== "other_conditions");
                      } else if (v.trim()) {
                        x.clauses.push({ id: Math.random().toString(36).slice(2, 14), key: "other_conditions", title: "Other agreed conditions", text: v, vars_def: {}, vars: {}, included: true, sensitive: false, note: "" });
                      }
                    })
                  }
                />
              </label>
            </section>

            {/* 3. What's in the contract */}
            <section className="card">
              <div className="row between">
                <h2 style={{ margin: 0 }}>3. Clauses in this contract</h2>
                <button className="small" onClick={saveStandard} disabled={!anyIncluded}>
                  Save as my standard
                </button>
              </div>
              <h3 className="sub">Included ({included.length})</h3>
              <ol className="incl-list">
                {included.map((c) => {
                  const miss = renderClause(c, d).missing;
                  return (
                    <li key={c.id} data-target={`clause:${c.id}`}>
                      <span className="grow">
                        {c.title}
                        {c.sensitive && (
                          <span className="tag-money" title="About money, deductions or penalties: worth checking with your adviser" aria-label="about money or penalties">
                            {" "}⚖
                          </span>
                        )}
                        {miss.length > 0 && <span className="badge warn">needs {joinList(miss)}</span>}
                      </span>
                      <button className="small ghost" onClick={() => setIncluded(c, false)} aria-label={`Remove ${c.title}`}>
                        Remove
                      </button>
                    </li>
                  );
                })}
              </ol>
              <details>
                <summary>Not included ({excluded.length})</summary>
                {Object.entries(lib.groups).map(([g, label]) => {
                  const xs = excluded.filter((c) => (libBy[c.key]?.group || "other") === g);
                  if (!xs.length) return null;
                  return (
                    <div key={g}>
                      <div className="small muted" style={{ marginTop: 8 }}>
                        {label}
                      </div>
                      <ul className="excl-list">
                        {xs.map((c) => (
                          <li key={c.id}>
                            <span className="grow">{c.title}</span>
                            <button className="small" onClick={() => setIncluded(c, true)} aria-label={`Add ${c.title}`}>
                              Add
                            </button>
                          </li>
                        ))}
                      </ul>
                    </div>
                  );
                })}
              </details>
            </section>

            {/* Advanced */}
            <details className="card advanced">
              <summary>
                <strong>Advanced:</strong> edit wording, change the order, add your own clause
              </summary>
              {d.clauses.map((c, idx) => (
                <div key={c.id} className={"clause" + (c.included ? "" : " off")} data-target={`edit:${c.id}`}>
                  <div className="row between">
                    <strong>
                      {c.title} {c.included ? "" : <span className="muted small">(not included)</span>}
                    </strong>
                    <span className="row" style={{ gap: 4 }}>
                      <button className="small ghost" disabled={idx === 0} onClick={() => update((x) => void ([x.clauses[idx - 1], x.clauses[idx]] = [x.clauses[idx], x.clauses[idx - 1]]))} aria-label={`Move ${c.title} up`}>
                        ↑
                      </button>
                      <button className="small ghost" disabled={idx === d.clauses.length - 1} onClick={() => update((x) => void ([x.clauses[idx + 1], x.clauses[idx]] = [x.clauses[idx], x.clauses[idx + 1]]))} aria-label={`Move ${c.title} down`}>
                        ↓
                      </button>
                    </span>
                  </div>
                  <label className="field">
                    <span className="lbl">Title (for you; not printed)</span>
                    <input value={c.title} onChange={(e) => update((x) => void (x.clauses[idx].title = e.target.value))} />
                  </label>
                  <label className="field">
                    <span className="lbl">Wording</span>
                    <textarea rows={4} value={c.text} onChange={(e) => update((x) => void (x.clauses[idx].text = e.target.value))} />
                    <div className="help">Printed exactly as typed. Parts in {"{{double_braces}}"} are the blanks you fill in above.</div>
                  </label>
                  <div className="row">
                    {libBy[c.key] && (
                      <>
                        <button className="small" onClick={() => setCompare(c)}>
                          Compare with original sample
                        </button>
                        {c.text !== libBy[c.key].text && (
                          <button className="small" onClick={() => update((x) => void (x.clauses[idx].text = libBy[c.key].text))}>
                            Reset to plain-English wording
                          </button>
                        )}
                      </>
                    )}
                    <button
                      className="small"
                      onClick={() =>
                        api
                          .post("/api/saved-clauses", { title: c.title, text: c.text, sensitive: c.sensitive })
                          .then(() => toast({ text: "Wording saved for reuse." }))
                          .catch((e) => toast({ text: errorText(e), bad: true }))
                      }
                    >
                      Save wording for reuse
                    </button>
                    {(c.key === "custom" || c.key === "other_conditions") && (
                      <button className="small danger" onClick={() => withUndo(`“${c.title}” deleted.`, (x) => void (x.clauses = x.clauses.filter((y) => y.id !== c.id)))}>
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              ))}
              <div className="row" style={{ marginTop: 12 }}>
                <select value={adding} onChange={(e) => setAdding(e.target.value)} style={{ flex: 1, minWidth: 200 }} aria-label="Add a clause">
                  <option value="">Add a clause…</option>
                  <option value="custom:">Blank clause of your own</option>
                  {saved.length > 0 && (
                    <optgroup label="My saved wording">
                      {saved.map((s) => (
                        <option key={s.id} value={`saved:${s.id}`}>
                          {s.title}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
                <button
                  disabled={!adding}
                  onClick={async () => {
                    const [kind, val] = adding.split(":");
                    try {
                      await action((revision, id) =>
                        api.post(`/api/drafts/${id}/clauses`, { revision, library_key: null, saved_clause_id: kind === "saved" ? val : null, title: kind === "custom" ? "My clause" : null, text: kind === "custom" ? "" : null })
                      );
                      setAdding("");
                      toast({ text: "Clause added at the end of the list." });
                    } catch (e) {
                      toast({ text: errorText(e), bad: true });
                    }
                  }}
                >
                  Add
                </button>
              </div>
            </details>

            {/* Page 3 box */}
            <section className="card stack" data-target="page3">
              <h2>Page 3 “Additional Terms” box on the form</h2>
              <Choice
                name="p3"
                label="Page 3 Additional Terms box"
                value={d.page3.mode}
                onChange={(v) => update((x) => void (x.page3.mode = v))}
                options={[
                  { value: "note", label: "A short note that the addendum is attached" },
                  { value: "lines", label: "Type short lines" },
                  { value: "blank", label: "Leave blank" },
                ]}
              />
              {d.page3.mode === "lines" &&
                d.page3.lines.map((l, i) => (
                  <label className="field" key={i}>
                    <span className="lbl">Line {i + 1}</span>
                    <input value={l} maxLength={140} onChange={(e) => update((x) => void (x.page3.lines[i] = e.target.value))} />
                  </label>
                ))}
            </section>
          </>
        )}
      </div>

      <aside className="addendum-side">
        <div className="sticky">
          <div className="row between">
            <h2 style={{ margin: 0 }}>Preview</h2>
            <button className="small ghost" onClick={exactPages} disabled={!anyIncluded && !d.inventory.include}>
              Exact pages
            </button>
          </div>
          <AddendumPreview d={d} />
        </div>
      </aside>

      {compare && libBy[compare.key] && (
        <Modal title={`Compare: ${compare.title}`} onClose={() => setCompare(null)}>
          <div className="compare">
            <div>
              <div className="lbl">Original sample wording</div>
              <p className="pre">{libBy[compare.key].original_text}</p>
            </div>
            <div>
              <div className="lbl">Plain-English wording</div>
              <p className="pre">{libBy[compare.key].text}</p>
            </div>
          </div>
          <p className="small muted">The plain-English version is meant to say the same thing more clearly. It hasn't been legally reviewed and may not have exactly the same legal effect.</p>
          <div className="row end">
            <button
              onClick={() => {
                const i = d.clauses.findIndex((x) => x.id === compare.id);
                update((x) => void (x.clauses[i].text = libBy[compare.key].original_text));
                setCompare(null);
              }}
            >
              Use the original wording
            </button>
            <button className="primary" onClick={() => setCompare(null)}>
              Close
            </button>
          </div>
        </Modal>
      )}
      {pdfPages && (
        <Modal title="Addendum pages, as they will print" onClose={() => setPdfPages(null)}>
          <div className="preview-pages">
            {pdfPages.map((p, i) => (
              <img key={i} src={`data:image/png;base64,${p}`} alt={`Addendum page ${i + 1}`} />
            ))}
          </div>
          {pdfPages.length === 0 && <p className="muted">No addendum pages.</p>}
        </Modal>
      )}
    </div>
  );
}
