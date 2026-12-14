import { type ReactNode, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { renderClause, resolveVar, varNames } from "../clauses";
import RowsEditor from "../components/RowsEditor";
import { Choice, errorText, Modal, useToast } from "../components/ui";
import { formatAED, formatDate, formatMoneyInput, parseMoney } from "../format";
import type { Clause, DraftData, StepKey, VarDef } from "../types";
import { EXIT_WORKS, exitWorksText, joinList, keysText, orderUtilities, SERVICES, setUtilities, UTILITY_VARS } from "./addendumHelpers";
import { focusTarget, useWizard } from "./ctx";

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

// ---------- a collapsible section with its status ----------

function Section({ title, status, open, target, children }: { title: string; status: ReactNode; open: boolean; target?: string; children: ReactNode }) {
  const [initial] = useState(open); // opened once from what's missing; after that, the person decides
  return (
    <details className="card section" open={initial} data-target={target}>
      <summary>
        <span className="section-title">{title}</span>
        {status}
      </summary>
      <div className="section-body stack">{children}</div>
    </details>
  );
}

function Pill({ n, optional }: { n: number; optional?: boolean }) {
  if (n) return <span className="pill warn">{n} to fill in</span>;
  return <span className={"pill " + (optional ? "" : "ok")}>{optional ? "Optional" : "Complete"}</span>;
}

// ---------- the step ----------

export default function StepAddendum() {
  const { draft, update, action, flush, goStep } = useWizard();
  const toast = useToast();
  const [lib, setLib] = useState<Library | null>(null);
  const [standard, setStandard] = useState<any>(null);
  const [saved, setSaved] = useState<any[]>([]);
  const [choosing, setChoosing] = useState(false);
  const [compare, setCompare] = useState<Clause | null>(null);
  const [adding, setAdding] = useState("");
  const [pdfPages, setPdfPages] = useState<string[] | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [wide] = useState(() => window.matchMedia?.("(min-width: 1101px)").matches ?? true);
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
    return orderUtilities(rows);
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
  const packLabel = pack === "standard" ? "My standard" : pack ? lib.packs[pack]?.label : "Your own selection";

  // ---- what is still missing: every blank of the included terms, once, with where to fill it ----
  const BOUND_STEP: Record<string, StepKey> = { furnishing: "property", property_usage: "property", security_deposit: "terms" };
  const sectionOf = (name: string) =>
    UTILITY_VARS.includes(name) ? "bills" : name === "exit_works" ? "leaving" : name === "access_items" ? "inventory" : "deal";
  const gaps: { key: string; label: string; where: string; section: string; go: () => void }[] = [];
  const seen = new Set<string>();
  for (const c of included) {
    if (!c.text.trim()) {
      gaps.push({ key: `text:${c.id}`, label: "Wording", where: c.title, section: "terms", go: () => focusTarget(`term:${c.id}`) });
      continue;
    }
    for (const name of varNames(c.text)) {
      if (resolveVar(name, c, d) !== null) continue;
      const def = c.vars_def[name];
      if (def?.kind === "bound") {
        const k = `bound:${def.source}`;
        if (seen.has(k)) continue;
        seen.add(k);
        gaps.push({ key: k, label: def.label.replace(/\s*\(from [^)]*\)/i, ""), where: "on an earlier step", section: "earlier", go: () => goStep(BOUND_STEP[def.source!] || "property", def.source) });
        continue;
      }
      if (seen.has(name)) continue;
      seen.add(name);
      gaps.push({
        key: name,
        label: def?.label || name,
        where: c.title,
        section: def ? sectionOf(name) : "terms",
        go: () => focusTarget(def ? `var:${name}` : `term:${c.id}`),
      });
    }
  }
  if (d.inventory.include && !d.inventory.items.some((i) => (i.item || "").trim()))
    gaps.push({ key: "inventory", label: "Inventory items", where: "Inventory", section: "inventory", go: () => focusTarget("inventory-items") });
  const SECTION_ORDER = ["deal", "bills", "leaving", "inventory", "terms", "earlier"];
  const SECTION_NAME: Record<string, string> = {
    deal: "The deal",
    bills: "Bills and utilities",
    leaving: "When the tenant leaves",
    inventory: "Inventory and keys",
    terms: "Terms in this contract",
  };
  const gapsIn = (sec: string) => gaps.filter((g) => g.section === sec).length;
  const dealQuestions = questions.filter((q) => sectionOf(q.name) === "deal");
  const hasDeal = YES_NO.some(({ key }) => d.clauses.some((x) => x.key === key)) || dealQuestions.length > 0;
  const P3_LABEL: Record<string, string> = { note: "Note that the addendum is attached", lines: "Your own short lines", blank: "Left blank" };

  // Move a term up or down among the included terms.
  const move = (c: Clause, dir: -1 | 1) =>
    update((x) => {
      const i = x.clauses.findIndex((y) => y.id === c.id);
      let j = i + dir;
      while (j >= 0 && j < x.clauses.length && !x.clauses[j].included) j += dir;
      if (j < 0 || j >= x.clauses.length) return;
      [x.clauses[i], x.clauses[j]] = [x.clauses[j], x.clauses[i]];
    });

  return (
    <div className="addendum-layout">
      <div className="addendum-main">
        {/* Overview: what's in, what's missing */}
        <section className="card add-summary" data-target="pack">
          <div className="row between" style={{ alignItems: "flex-start" }}>
            <div className="grow">
              <h2>Additional terms</h2>
              <p className="muted" style={{ margin: 0 }}>
                {showChooser ? "Choose a starting set. You can change any term afterwards." : `${included.length} term${included.length === 1 ? "" : "s"} included · started from ${packLabel}`}
              </p>
            </div>
            {!showChooser && (
              <button className="small" onClick={() => setChoosing(true)}>
                Change starting set
              </button>
            )}
          </div>

          {showChooser ? (
            <>
              <div className="option-cards" style={{ marginTop: 16 }}>
                {packOptions.map((p) => (
                  <button key={p.key} className={"option-card" + (p.key === suggested ? " suggested" : "")} onClick={() => applyPack(p.key)}>
                    <strong>{p.label}</strong>
                    <span className="small muted">
                      {PACK_HELP[p.key]}
                      {p.key !== "empty" && p.key !== "standard" ? ` ${lib.packs[p.key].clauses.length} terms.` : ""}
                    </span>
                    {p.key === suggested && <span className="small" style={{ color: "var(--navy-2)", fontWeight: 600 }}>Matches this property</span>}
                  </button>
                ))}
              </div>
              {(pack || anyIncluded) && (
                <button className="small ghost" style={{ marginTop: 8 }} onClick={() => setChoosing(false)}>
                  Keep the current terms
                </button>
              )}
            </>
          ) : gaps.length ? (
            <div className="gaps" role="status">
              <strong>Still to fill in</strong>
              <ul>
                {gaps.length <= 6
                  ? gaps.map((g) => (
                      <li key={g.key}>
                        <button className="linklike" onClick={g.go}>
                          {g.label}
                        </button>{" "}
                        <span className="muted small">· {g.where}</span>
                      </li>
                    ))
                  : SECTION_ORDER.map((sec) => {
                      const xs = gaps.filter((g) => g.section === sec);
                      if (!xs.length) return null;
                      if (sec === "earlier")
                        return xs.map((g) => (
                          <li key={g.key}>
                            <button className="linklike" onClick={g.go}>
                              {g.label}
                            </button>{" "}
                            <span className="muted small">· on an earlier step</span>
                          </li>
                        ));
                      return (
                        <li key={sec}>
                          <button className="linklike" onClick={xs[0].go}>
                            {SECTION_NAME[sec]}
                          </button>{" "}
                          <span className="muted small">
                            · {xs.length} detail{xs.length === 1 ? "" : "s"}
                          </span>
                        </li>
                      );
                    })}
              </ul>
            </div>
          ) : (
            <p className="gaps done" role="status">
              Everything the terms need is filled in.
            </p>
          )}
          <p className="small muted" style={{ margin: "14px 0 0" }}>
            A plain-English drafting aid, not legal advice. Have your standard set checked once by a Dubai lawyer.
          </p>
        </section>

        {!showChooser && (
          <>
            {hasDeal && (
              <Section title="The deal" status={<Pill n={gapsIn("deal")} />} open={gapsIn("deal") > 0}>
                {YES_NO.map(({ key, q }) => {
                  const c = d.clauses.find((x) => x.key === key);
                  if (!c) return null;
                  return (
                    <div key={key} className="yesno">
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
                {dealQuestions.length > 0 && (
                  <div className="grid2">
                    {dealQuestions.map((q) => (
                      <div key={q.name} className="field" data-target={`var:${q.name}`}>
                        <label className="lbl" htmlFor={`v-${q.name}`} data-target={`clause:${q.clauses[0].id}`}>
                          {q.def.label}
                        </label>
                        <VarField id={`v-${q.name}`} def={q.def} value={firstVal(q.name)} onChange={(v) => setVar(q.name, v)} />
                        <div className="help">
                          {q.def.hint ? `${q.def.hint} ` : ""}Used in: {joinList(q.clauses.map((c) => c.title))}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Section>
            )}

            {UTILITY_VARS.some(uses) && (
              <Section title="Bills and utilities" status={<Pill n={gapsIn("bills")} />} open={gapsIn("bills") > 0} target="utilities">
                <p className="help" style={{ margin: 0 }}>
                  Choose who pays each service. Only what you choose is written into the terms about bills.
                </p>
                <div className="util-table" role="group" aria-label="Who pays each service">
                  {utilRows.map((r) => (
                    <div key={r.service} className="util-row">
                      <span className="util-name">{r.service}</span>
                      <div className="seg" role="radiogroup" aria-label={`${r.service}: who pays`}>
                        {[
                          { value: "tenant", label: "Tenant" },
                          { value: "landlord", label: "Landlord" },
                          { value: "", label: "Not applicable" },
                        ].map((o) => (
                          <button
                            key={o.value}
                            type="button"
                            role="radio"
                            aria-checked={(r.responsible || "") === o.value}
                            className={(r.responsible || "") === o.value ? "on" : ""}
                            onClick={() => setUtil(r.service, { responsible: o.value })}
                          >
                            {o.label}
                          </button>
                        ))}
                      </div>
                      <input
                        aria-label={`${r.service} provider (optional)`}
                        placeholder="Provider (optional)"
                        value={r.provider}
                        onChange={(e) => setUtil(r.service, { provider: e.target.value })}
                      />
                    </div>
                  ))}
                </div>
                <details className="sub-details">
                  <summary>How the bills are worded in the terms</summary>
                  <div className="stack" style={{ marginTop: 10 }}>
                    {included
                      .filter((c) => UTILITY_VARS.some((n) => n in c.vars_def))
                      .map((c) =>
                        UTILITY_VARS.filter((n) => n in c.vars_def).map((n) => (
                          <label key={c.id + n} className="field" data-target={`var:${n}`}>
                            <span className="lbl" data-target={`clause:${c.id}`}>
                              {c.vars_def[n].label} <span className="muted small">· {c.title}</span>
                            </span>
                            <input value={c.vars[n] ?? ""} onChange={(e) => update((x) => void (x.clauses.find((y) => y.id === c.id)!.vars[n] = e.target.value))} />
                          </label>
                        ))
                      )}
                  </div>
                </details>
              </Section>
            )}

            {uses("exit_works") && (
              <Section title="When the tenant leaves" status={<Pill n={gapsIn("leaving")} />} open={gapsIn("leaving") > 0}>
                <fieldset>
                  <legend className="lbl">The tenant pays for</legend>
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
                </fieldset>
                <label className="field" data-target="var:exit_works">
                  <span className="lbl">As written in the term (you can edit it)</span>
                  <input value={firstVal("exit_works") ?? ""} onChange={(e) => setVar("exit_works", e.target.value)} />
                </label>
              </Section>
            )}

            <Section
              title="Inventory and keys"
              status={<Pill n={gapsIn("inventory")} optional={!d.inventory.include && !uses("access_items")} />}
              open={gapsIn("inventory") > 0}
              target="inventory"
            >
              <label className="check">
                <input type="checkbox" checked={d.inventory.include} onChange={(e) => update((x) => void (x.inventory.include = e.target.checked))} />
                <span>
                  Include an inventory in the addendum
                  <div className="help">{furnished ? "Suggested, because the unit is furnished." : "Optional. Useful for appliances and fixtures in an unfurnished unit too."}</div>
                </span>
              </label>
              {d.inventory.include && (
                <div data-target="inventory-items">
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
                </div>
              )}
              {d.inventory.include && (
                <label className="field">
                  <span className="lbl">Condition notes (optional)</span>
                  <textarea value={d.property.handover_notes} onChange={(e) => update((x) => void (x.property.handover_notes = e.target.value))} />
                </label>
              )}
              <div data-target="keys">
                <div className="lbl">Keys and access devices handed over</div>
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
              </div>
              {uses("access_items") && (
                <label className="field" data-target="var:access_items">
                  <span className="lbl">Access items named in the keys term</span>
                  <input value={firstVal("access_items") ?? ""} onChange={(e) => setVar("access_items", e.target.value)} />
                  {keysText(d.property.keys) && keysText(d.property.keys) !== firstVal("access_items") && (
                    <button className="small ghost" onClick={() => setVar("access_items", keysText(d.property.keys))}>
                      Use the list above: “{keysText(d.property.keys)}”
                    </button>
                  )}
                </label>
              )}
            </Section>

            <Section
              title={`Terms in this contract (${included.length})`}
              status={<Pill n={gapsIn("terms")} />}
              open={gapsIn("terms") > 0}
            >
              <p className="help" style={{ margin: 0 }}>
                Open a term to read its full wording, edit it, move it or remove it. Blanks still to fill in are shown in red.
              </p>
              <ol className="term-list">
                {included.map((c, n) => {
                  const r = renderClause(c, d);
                  const pos = included.indexOf(c);
                  return (
                    <li key={c.id} data-target={`clause:${c.id}`}>
                      <details className="term" data-target={`term:${c.id}`} open={editing === c.id || undefined}>
                        <summary>
                          <span className="term-no">{n + 1}</span>
                          <span className="term-title">{c.title}</span>
                          {r.missing.length > 0 && <span className="pill warn">Needs {joinList(r.missing)}</span>}
                        </summary>
                        <div className="term-body">
                          <p className="term-text">
                            {r.parts.map((p, i) => (
                              <span key={i} className={p.missing ? "missing" : undefined}>
                                {p.text}
                              </span>
                            ))}
                          </p>
                          {c.sensitive && <p className="help">This term is about money, deductions or penalties: worth checking with your adviser.</p>}
                          {editing === c.id && (
                            <div className="split-box" data-target={`edit:${c.id}`}>
                              <label className="field">
                                <span className="lbl">Name of the term (for you; not printed)</span>
                                <input value={c.title} onChange={(e) => update((x) => void (x.clauses.find((y) => y.id === c.id)!.title = e.target.value))} />
                              </label>
                              <label className="field">
                                <span className="lbl">Wording</span>
                                <textarea rows={6} value={c.text} onChange={(e) => update((x) => void (x.clauses.find((y) => y.id === c.id)!.text = e.target.value))} />
                                <div className="help">Printed exactly as typed. Parts in {"{{double_braces}}"} are blanks filled in from your answers.</div>
                              </label>
                              <div className="row">
                                {libBy[c.key] && c.text !== libBy[c.key].text && (
                                  <button className="small" onClick={() => update((x) => void (x.clauses.find((y) => y.id === c.id)!.text = libBy[c.key].text))}>
                                    Reset to plain-English wording
                                  </button>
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
                          )}
                          <div className="row term-actions">
                            <button className="small" onClick={() => setEditing(editing === c.id ? null : c.id)}>
                              {editing === c.id ? "Done editing" : "Edit wording"}
                            </button>
                            {libBy[c.key] && (
                              <button className="small ghost" onClick={() => setCompare(c)}>
                                Compare with the original
                              </button>
                            )}
                            <span className="spacer" />
                            <button className="small ghost" disabled={pos === 0} onClick={() => move(c, -1)} aria-label={`Move ${c.title} up`}>
                              ↑ Up
                            </button>
                            <button className="small ghost" disabled={pos === included.length - 1} onClick={() => move(c, 1)} aria-label={`Move ${c.title} down`}>
                              ↓ Down
                            </button>
                            <button className="small ghost danger" onClick={() => setIncluded(c, false)} aria-label={`Remove ${c.title}`}>
                              Remove
                            </button>
                          </div>
                        </div>
                      </details>
                    </li>
                  );
                })}
              </ol>
              {included.length === 0 && <p className="muted">No terms yet. Add one below.</p>}

              <details className="sub-details">
                <summary>Add a term ({excluded.length} more available)</summary>
                <div style={{ marginTop: 8 }}>
                  {Object.entries(lib.groups).map(([g, label]) => {
                    const xs = excluded.filter((c) => (libBy[c.key]?.group || "other") === g);
                    if (!xs.length) return null;
                    return (
                      <div key={g} className="add-group">
                        <div className="small muted">{label}</div>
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
                  <div className="row" style={{ marginTop: 12 }}>
                    <select value={adding} onChange={(e) => setAdding(e.target.value)} style={{ flex: 1, minWidth: 200 }} aria-label="Add your own term">
                      <option value="">Your own term…</option>
                      <option value="custom:">Blank term of your own</option>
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
                          toast({ text: "Term added at the end of the list." });
                        } catch (e) {
                          toast({ text: errorText(e), bad: true });
                        }
                      }}
                    >
                      Add
                    </button>
                  </div>
                </div>
              </details>

              <label className="field" data-target={otherClause ? `clause:${otherClause.id}` : "other"}>
                <span className="lbl">Any other agreed conditions (optional)</span>
                <textarea
                  value={otherClause?.text ?? ""}
                  placeholder="Written exactly as you type it, as its own term."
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

              <div className="row end">
                <button className="small" onClick={saveStandard} disabled={!anyIncluded}>
                  Save these terms as my standard
                </button>
              </div>
            </Section>

            <Section title="“Additional Terms” box on page 3 of the form" status={<span className="pill">{P3_LABEL[d.page3.mode] || ""}</span>} open={false} target="page3">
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
            </Section>
          </>
        )}
      </div>

      <aside className="addendum-side">
        <details className="sticky preview-box" open={wide}>
          <summary>
            <span className="section-title">Preview of the addendum</span>
          </summary>
          <div className="row end" style={{ marginTop: 6 }}>
            <button className="small ghost" onClick={exactPages} disabled={!anyIncluded && !d.inventory.include}>
              Show the exact printed pages
            </button>
          </div>
          <AddendumPreview d={d} />
        </details>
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
