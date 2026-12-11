import { useEffect, useState } from "react";
import { api } from "../api";
import { renderClause } from "../clauses";
import RowsEditor from "../components/RowsEditor";
import { Choice, errorText, useToast } from "../components/ui";
import { formatMoneyInput, parseMoney } from "../format";
import type { Clause, VarDef } from "../types";
import { useWizard } from "./ctx";

function VarInput({ c, name, def }: { c: Clause; name: string; def: VarDef }) {
  const { draft, update, goStep } = useWizard();
  const raw = c.vars[name];
  const setVar = (v: any) =>
    update((d) => {
      const cl = d.clauses.find((x) => x.id === c.id)!;
      cl.vars = { ...cl.vars, [name]: v };
    });
  const [moneyText, setMoneyText] = useState(def.kind === "money" ? formatMoneyInput(raw) : "");
  if (def.kind === "bound") {
    const shown = renderClause({ ...c, text: `{{${name}}}` }, draft.data).text;
    const step = def.source === "security_deposit" ? "terms" : "property";
    return (
      <div className="field">
        <span className="lbl">{def.label}</span>
        <div className="row small">
          <span className={shown.startsWith("[") ? "missing" : ""}>{shown.startsWith("[") ? "Not entered yet" : shown}</span>
          <button className="small ghost" onClick={() => goStep(step as any)}>
            Change in {step === "terms" ? "Terms" : "Property"}
          </button>
        </div>
      </div>
    );
  }
  let input;
  if (def.kind === "choice") {
    input = (
      <select value={raw ?? ""} onChange={(e) => setVar(e.target.value || null)}>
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
  } else if (def.kind === "money") {
    const p = parseMoney(moneyText);
    input = (
      <input
        inputMode="decimal"
        placeholder="AED (enter this deal's figure)"
        className={p === "invalid" ? "invalid" : ""}
        value={moneyText}
        onChange={(e) => {
          setMoneyText(e.target.value);
          const v = parseMoney(e.target.value);
          if (v !== "invalid") setVar(v);
        }}
      />
    );
  } else if (def.kind === "date") {
    input = <input type="date" value={raw ?? ""} onChange={(e) => setVar(e.target.value || null)} />;
  } else if (def.multiline) {
    input = <textarea value={raw ?? ""} onChange={(e) => setVar(e.target.value)} />;
  } else {
    input = <input value={raw ?? ""} onChange={(e) => setVar(e.target.value)} />;
  }
  return (
    <label className="field">
      <span className="lbl">{def.label}</span>
      {input}
      {def.hint && <div className="help">{def.hint}</div>}
    </label>
  );
}

function ClauseCard({ c, n, total, libraryText }: { c: Clause; n: number | null; total: number; libraryText?: string }) {
  const { draft, server, update, action } = useWizard();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const { parts, missing } = renderClause(c, draft.data);
  const srvClause = server.data.clauses.find((x) => x.id === c.id);
  const confirmed = !!server.status.clauses[c.id] && JSON.stringify(srvClause) === JSON.stringify(c) && renderClause(srvClause!, server.data).text === renderClause(c, draft.data).text;
  const idx = draft.data.clauses.findIndex((x) => x.id === c.id);
  const mut = (fn: (cl: Clause) => void) =>
    update((d) => {
      fn(d.clauses.find((x) => x.id === c.id)!);
    });
  const move = (dir: number) =>
    update((d) => {
      const j = idx + dir;
      if (j < 0 || j >= d.clauses.length) return;
      [d.clauses[idx], d.clauses[j]] = [d.clauses[j], d.clauses[idx]];
    });

  async function confirmIt() {
    try {
      await action((revision, id) => api.post(`/api/drafts/${id}/confirm`, { revision, clauses: [c.id] }));
      toast({ text: "Wording confirmed." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }
  async function saveWording() {
    try {
      await api.post("/api/saved-clauses", { title: c.title, text: c.text, sensitive: c.sensitive });
      toast({ text: "Saved to your clause library for future contracts." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  const varNames = Object.keys(c.vars_def);
  return (
    <div className={"clause" + (c.included ? "" : " off")}>
      <div className="row" style={{ alignItems: "flex-start" }}>
        <label className="check" style={{ flex: 1 }}>
          <input type="checkbox" checked={c.included} onChange={(e) => mut((cl) => void (cl.included = e.target.checked))} />
          <span>
            <strong>
              {c.included && n ? `${n}. ` : ""}
              {c.title}
            </strong>
            <br />
            <span className="row" style={{ gap: 4, marginTop: 4 }}>
              {c.included ? <span className="badge info">included</span> : <span className="badge">not included</span>}
              {c.sensitive && <span className="badge gold">needs professional review</span>}
              {c.included && (missing.length ? <span className="badge bad">needs {missing.length} detail(s)</span> : confirmed ? <span className="badge ok">✓ confirmed</span> : <span className="badge warn">not confirmed</span>)}
            </span>
          </span>
        </label>
        <button className="small ghost" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? "Close" : "Edit"}
        </button>
      </div>
      {(c.included || open) && (
        <div className="rendered" style={{ marginTop: 10 }}>
          {parts.map((p, i) =>
            p.missing ? (
              <span key={i} className="missing">
                {p.text}
              </span>
            ) : (
              <span key={i}>{p.text}</span>
            )
          )}
        </div>
      )}
      {(open || c.included) && varNames.length > 0 && (
        <div className="grid2" style={{ marginTop: 10 }}>
          {varNames.map((name) => (
            <VarInput key={name} c={c} name={name} def={c.vars_def[name]} />
          ))}
        </div>
      )}
      {open && (
        <div className="stack" style={{ marginTop: 10 }}>
          {c.note && <div className="notice info small">{c.note}</div>}
          <label className="field">
            <span className="lbl">Title (for you; not printed)</span>
            <input value={c.title} onChange={(e) => mut((cl) => void (cl.title = e.target.value))} />
          </label>
          <label className="field">
            <span className="lbl">Wording</span>
            <textarea rows={5} value={c.text} onChange={(e) => mut((cl) => void (cl.text = e.target.value))} />
            <div className="help">
              Your wording is printed exactly as typed. Parts in {"{{double_braces}}"} are filled from the details above. Type a new {"{{name}}"} to add your own blank.
            </div>
          </label>
          <div className="row">
            {libraryText !== undefined && libraryText !== c.text && (
              <button className="small" onClick={() => mut((cl) => void (cl.text = libraryText))}>
                Reset to library wording
              </button>
            )}
            <button className="small" onClick={saveWording}>
              Save wording for reuse
            </button>
            <span className="spacer" />
            <button className="small ghost" onClick={() => move(-1)} disabled={idx === 0} aria-label="Move up">
              ↑ Up
            </button>
            <button className="small ghost" onClick={() => move(1)} disabled={idx === total - 1} aria-label="Move down">
              ↓ Down
            </button>
            <button className="small danger" onClick={() => update((d) => void (d.clauses = d.clauses.filter((x) => x.id !== c.id)))}>
              Remove
            </button>
          </div>
        </div>
      )}
      {c.included && !missing.length && !confirmed && (
        <div className="row" style={{ marginTop: 10 }}>
          <button className="small primary" onClick={confirmIt}>
            I've read it. Confirm this wording
          </button>
        </div>
      )}
    </div>
  );
}

export default function StepAddendum() {
  const { draft, server, update, action } = useWizard();
  const toast = useToast();
  const [library, setLibrary] = useState<any[]>([]);
  const [saved, setSaved] = useState<any[]>([]);
  const [adding, setAdding] = useState("");
  useEffect(() => {
    api.get("/api/clause-library").then(setLibrary).catch(() => {});
    api.get("/api/saved-clauses").then(setSaved).catch(() => {});
  }, []);
  const d = draft.data;
  const inv = d.inventory;
  const furnished = d.property.furnishing === "furnished" || d.property.furnishing === "partly_furnished";
  const invConfirmed = server.status.inventory && JSON.stringify(server.data.inventory) === JSON.stringify(inv);
  const libText = Object.fromEntries(library.map((l) => [l.key, l.text]));
  const presentKeys = new Set(d.clauses.map((c) => c.key));
  let n = 0;

  async function addClause() {
    if (!adding) return;
    const [kind, val] = adding.split(":");
    try {
      await action((revision, id) =>
        api.post(`/api/drafts/${id}/clauses`, {
          revision,
          library_key: kind === "lib" ? val : null,
          saved_clause_id: kind === "saved" ? val : null,
          title: kind === "custom" ? "Custom clause" : null,
          text: kind === "custom" ? "" : null,
        })
      );
      setAdding("");
      toast({ text: "Clause added at the end. Edit and confirm it below." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  async function confirmInventory() {
    try {
      await action((revision, id) => api.post(`/api/drafts/${id}/confirm`, { revision, inventory: true }));
      toast({ text: "Inventory confirmed." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  return (
    <div>
      <div className="notice warn">
        These clauses are editable drafts based on earlier samples. They aren't approved legal wording. Items marked “needs professional review” (deposit deductions,
        penalties, notice periods, repainting and similar) should be checked by a qualified Dubai professional. Nothing is filled in without your input.
      </div>
      <div className="card stack">
        <h2>Inventory</h2>
        <label className="check">
          <input type="checkbox" checked={inv.include} onChange={(e) => update((x) => void (x.inventory.include = e.target.checked))} />
          <span>
            Include an inventory in the addendum
            <div className="help">
              {furnished
                ? "Suggested, because the unit is marked furnished."
                : d.property.furnishing === "unknown"
                ? "Furnishing isn't confirmed yet (see Property)."
                : "Also useful for unfurnished units, e.g. to list appliances or fixtures."}
            </div>
          </span>
        </label>
        {inv.include && (
          <>
            <RowsEditor
              rows={inv.items}
              cols={[
                { key: "item", label: "Item" },
                { key: "qty", label: "Qty", type: "number" },
                { key: "condition", label: "Condition", placeholder: "e.g. Good, light wear" },
              ]}
              onChange={(items) => update((x) => void (x.inventory.items = items))}
              addLabel="Add item"
              empty="No items yet. There's no pre-filled list; add what is actually supplied."
              blank={() => ({ id: Math.random().toString(36).slice(2, 10), item: "", qty: "", condition: "" })}
            />
            <div className="row">
              {invConfirmed ? <span className="badge ok">✓ inventory confirmed</span> : <span className="badge warn">not confirmed</span>}
              {!invConfirmed && inv.items.length > 0 && (
                <button className="small primary" onClick={confirmInventory}>
                  Confirm inventory
                </button>
              )}
            </div>
          </>
        )}
      </div>

      <div className="card">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Additional clauses</h2>
          <span className="small muted">{d.clauses.filter((c) => c.included).length} included</span>
        </div>
        <p className="small muted">Tick a clause to include it. Its full wording is shown; open it to edit the text or reorder it.</p>
        {d.clauses.map((c) => {
          if (c.included) n += 1;
          return <ClauseCard key={c.id} c={c} n={c.included ? n : null} total={d.clauses.length} libraryText={libText[c.key]} />;
        })}
        <div className="row" style={{ marginTop: 12 }}>
          <select value={adding} onChange={(e) => setAdding(e.target.value)} style={{ flex: 1, minWidth: 200 }} aria-label="Add a clause">
            <option value="">Add a clause…</option>
            <option value="custom:">Blank custom clause</option>
            {saved.length > 0 && (
              <optgroup label="My saved wording">
                {saved.map((s) => (
                  <option key={s.id} value={`saved:${s.id}`}>
                    {s.title}
                  </option>
                ))}
              </optgroup>
            )}
            <optgroup label="Library">
              {library
                .filter((l) => !presentKeys.has(l.key))
                .map((l) => (
                  <option key={l.key} value={`lib:${l.key}`}>
                    {l.title}
                  </option>
                ))}
            </optgroup>
          </select>
          <button onClick={addClause} disabled={!adding}>
            Add
          </button>
        </div>
      </div>

      <div className="card stack">
        <h2>Page 3 “Additional Terms” box</h2>
        <Choice
          name="p3"
          value={d.page3.mode}
          onChange={(v) => update((x) => void (x.page3.mode = v))}
          options={[
            { value: "note", label: "Short note that the addendum is attached" },
            { value: "lines", label: "Type short lines" },
            { value: "blank", label: "Leave blank" },
          ]}
        />
        {d.page3.mode === "note" && <p className="small muted">The note is printed on line 1 only when there's an addendum and it fits.</p>}
        {d.page3.mode === "lines" &&
          d.page3.lines.map((l, i) => (
            <label className="field" key={i}>
              <span className="lbl">Line {i + 1}</span>
              <input value={l} maxLength={140} onChange={(e) => update((x) => void (x.page3.lines[i] = e.target.value))} />
            </label>
          ))}
      </div>
    </div>
  );
}
