import { useEffect, useState } from "react";
import { api } from "../api";
import { Choice, errorText, useToast } from "../components/ui";
import { formatAED } from "../format";
import { QUICK_ITEMS, type DraftData, type QuickData } from "../types";
import { useWizard } from "../wizard/ctx";
import FieldInput from "../wizard/FieldInput";
import { MoneyCell } from "../wizard/StepTerms";

const EMPTY: QuickData = {
  admin_charge: null,
  items: [],
  custom_items: [],
  items_from_profile: false,
  no_item_list: false,
  address_override: "",
  wording: { furnished: [], unfurnished: [] },
  wording_hash: "",
};

/** The address printed in the addendum heading, as the server builds it (never guessed). */
export function addendumAddress(d: DraftData): { text: string; missing: string[] } {
  const q = d.quick || EMPTY;
  if (q.address_override.trim()) return { text: q.address_override.trim().toUpperCase(), missing: [] };
  const v = (k: string) => String(d.fields[k]?.v ?? "").trim();
  const missing = [
    ["property_no", "Property no."],
    ["building_name", "Building name"],
    ["location", "Location"],
  ]
    .filter(([k]) => !v(k))
    .map(([, l]) => l);
  const parts = [v("property_no") && `APT NO ${v("property_no")}`, v("building_name"), v("location"), "DUBAI", "UAE"].filter(Boolean);
  return { text: parts.join(", ").toUpperCase(), missing };
}

function fill(line: string, d: DraftData): string {
  const q = d.quick || EMPTY;
  const dep = d.fields.security_deposit?.v;
  const plain = (fils: any) => (typeof fils === "number" ? formatAED(fils).replace(/^AED\s*/, "").replace(/\.00$/, "").replace(/,/g, "") : "____");
  return line
    .replace("{deposit}", plain(dep))
    .replace("{admin_charge}", plain(q.admin_charge))
    .replace("{apartment_no}", String(d.fields.property_no?.v || "____"))
    .replace("{items}", "(the items listed below)");
}

function CustomItems() {
  const { draft, update } = useWizard();
  const [text, setText] = useState("");
  const q = draft.data.quick || EMPTY;
  const add = () => {
    const t = text.trim();
    if (!t) return;
    update((d) => {
      const qq = d.quick!;
      if (!qq.custom_items.includes(t)) qq.custom_items.push(t);
    });
    setText("");
  };
  return (
    <div className="stack" style={{ gap: 8 }}>
      {q.custom_items.map((c, i) => (
        <div key={c} className="row">
          <span className="grow">{c}</span>
          <button className="small" aria-label={`Remove ${c}`} onClick={() => update((d) => void d.quick!.custom_items.splice(i, 1))}>
            Remove
          </button>
        </div>
      ))}
      <div className="row">
        <input
          aria-label="Another item"
          placeholder="Another item, e.g. Shoe rack"
          value={text}
          maxLength={120}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && (e.preventDefault(), add())}
          style={{ flex: 1 }}
        />
        <button onClick={add} disabled={!text.trim()}>
          Add
        </button>
      </div>
    </div>
  );
}

function WordingNotice() {
  const { draft, action } = useWizard();
  const toast = useToast();
  const [current, setCurrent] = useState<string | null>(null);
  const [kept, setKept] = useState(false);
  useEffect(() => {
    api
      .get("/api/standard-addendum")
      .then((w) => setCurrent(w.hash))
      .catch(() => {});
  }, []);
  const q = draft.data.quick;
  if (draft.data.renewal_of) return null; // a renewal keeps the original's wording, word for word
  if (!q || !current || current === q.wording_hash || kept) return null;
  return (
    <div className="notice info">
      The standard addendum wording was changed after this contract was started. This contract still uses the wording it started with.
      <div className="row" style={{ marginTop: 8 }}>
        <button
          className="small"
          onClick={() =>
            action((revision, id) => api.post(`/api/drafts/${id}/quick/use-current-wording`, { revision }))
              .then(() => toast({ text: "Now using the current standard wording." }))
              .catch((e) => toast({ text: errorText(e), bad: true }))
          }
        >
          Use the new wording
        </button>
        <button className="small ghost" onClick={() => setKept(true)}>
          Keep this one
        </button>
      </div>
    </div>
  );
}

export default function StepAddendumQuick() {
  const { draft, update } = useWizard();
  const d = draft.data;
  const q = d.quick || EMPTY;
  const furn = d.property.furnishing;
  const furnished = furn === "furnished" || furn === "partly_furnished";
  const chosen = furn === "furnished" || furn === "unfurnished" || furn === "partly_furnished";
  const lines = furnished ? q.wording.furnished : furn === "unfurnished" ? q.wording.unfurnished : [];
  const addr = addendumAddress(d);
  const setQ = (patch: Partial<QuickData>) => update((x) => void Object.assign(x.quick!, patch));
  const toggle = (item: string) =>
    update((x) => {
      const s = new Set(x.quick!.items);
      s.has(item) ? s.delete(item) : s.add(item);
      x.quick!.items = QUICK_ITEMS.filter((i) => s.has(i));
    });

  return (
    <div>
      <WordingNotice />
      <section className="card">
        <h2>Is the property furnished?</h2>
        <Choice
          id="q-furnishing"
          name="furnishing"
          label="Is the property furnished?"
          value={chosen ? (furnished ? "furnished" : "unfurnished") : null}
          onChange={(v) => update((x) => void (x.property.furnishing = v as any))}
          options={[
            { value: "furnished", label: "Furnished" },
            { value: "unfurnished", label: "Unfurnished" },
          ]}
        />
        {chosen && (
          <p className="small muted" style={{ marginBottom: 0 }}>
            {furnished ? "23 clauses, including furnished deductions and the item list." : "21 clauses, without the furnished-only clauses."}
          </p>
        )}
      </section>

      <section className="card">
        <h2>Amounts in the addendum</h2>
        <div className="grid2">
          <FieldInput fkey="security_deposit" help="The same value as on page 1. Changing it here changes both." />
          <label className="field" data-target="q-admin_charge">
            <span className="lbl">Admin charge at yearly renewal</span>
            <MoneyCell value={q.admin_charge} onChange={(v) => setQ({ admin_charge: v })} label="Admin charge at yearly renewal" />
            <div className="help">Printed in the clause on administration charges.</div>
          </label>
        </div>
      </section>

      {furnished && (
        <section className="card" data-target="q-items">
          <h2>Items handed over</h2>
          {q.items_from_profile && (q.items.length > 0 || q.custom_items.length > 0) && (
            <div className="notice warn small">Ticked from the saved property. Check they're still there.</div>
          )}
          <div className="item-grid">
            {QUICK_ITEMS.map((i) => (
              <label key={i} className={"check" + (q.items.includes(i) ? " on" : "")}>
                <input type="checkbox" aria-label={i} checked={q.items.includes(i)} onChange={() => toggle(i)} />
                <span>{i}</span>
              </label>
            ))}
          </div>
          <h3 style={{ marginTop: 18 }}>Other items</h3>
          <CustomItems />
          {q.items.length === 0 && q.custom_items.length === 0 && (
            <label className="check" style={{ marginTop: 12 }}>
              <input type="checkbox" checked={q.no_item_list} onChange={(e) => setQ({ no_item_list: e.target.checked })} />
              <span>Leave the list blank, to write it by hand</span>
            </label>
          )}
        </section>
      )}

      <section className="card" data-target="q-address">
        <h2>Address in the addendum heading</h2>
        <p className="mono" style={{ margin: "0 0 8px" }}>
          ADDENDUM - {addr.text}
        </p>
        {addr.missing.length > 0 && <p className="small err">Missing from page 1: {addr.missing.join(", ")}. Add them in step 1, or type the address below.</p>}
        <details open={!!q.address_override}>
          <summary className="small">Type a different address</summary>
          <label className="field" style={{ marginTop: 8 }}>
            <span className="lbl">Address (replaces the printed address)</span>
            <input value={q.address_override} maxLength={160} onChange={(e) => setQ({ address_override: e.target.value })} />
          </label>
        </details>
      </section>

      {lines.length > 0 && (
        <section className="card" data-target="q-wording">
          <details>
            <summary>View the standard wording ({lines.length} clauses)</summary>
            <ol className="wording-list">
              {lines.map((l, i) => (
                <li key={i}>{fill(l, d)}</li>
              ))}
            </ol>
            <p className="small muted">
              Every clause is printed as shown. To change the standard wording for new contracts, use “Standard addendum wording” on the Create page.
            </p>
          </details>
        </section>
      )}
    </div>
  );
}
