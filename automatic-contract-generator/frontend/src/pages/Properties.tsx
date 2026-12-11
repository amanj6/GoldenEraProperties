import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import RowsEditor from "../components/RowsEditor";
import { Choice, errorText, Modal, OverwriteList, useConfirm, useToast } from "../components/ui";
import { FIELD, type PropertyProfile } from "../types";

const PROP_KEYS = ["building_name", "property_no", "property_type", "area_sqm", "location", "plot_no", "makani_no", "dewa_premises_no"];
export const FURNISHING_OPTIONS = [
  { value: "unknown", label: "Not confirmed" },
  { value: "unfurnished", label: "Unfurnished" },
  { value: "partly_furnished", label: "Partly furnished" },
  { value: "furnished", label: "Furnished" },
] as const;
export const UTIL_COLS = [
  { key: "service", label: "Service", placeholder: "e.g. Electricity & water" },
  { key: "provider", label: "Provider", placeholder: "Provider name" },
  {
    key: "responsible",
    label: "Paid by",
    type: "select" as const,
    options: [
      { value: "tenant", label: "Tenant" },
      { value: "landlord", label: "Landlord" },
      { value: "unset", label: "Not agreed yet" },
    ],
  },
];

type PData = PropertyProfile["data"];
const blank = (): PData => ({ label: "", fields: {}, furnishing: "unknown", utilities: [], keys: [], inventory: [], handover_notes: "" });

export function PropertyForm({
  initial,
  onSaved,
  onCancel,
}: {
  initial?: { id?: string; data: PData };
  onSaved: (p: PropertyProfile) => void;
  onCancel: () => void;
}) {
  const [d, setD] = useState<PData>(initial ? JSON.parse(JSON.stringify(initial.data)) : blank());
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const confirm = useConfirm();
  const setField = (k: string, v: string) => setD({ ...d, fields: { ...d.fields, [k]: v } });

  async function save(confirmDuplicate = false) {
    setErr(null);
    setErrs({});
    try {
      const body = { data: d, confirm_duplicate: confirmDuplicate };
      const p = initial?.id ? await api.put(`/api/properties/${initial.id}`, body) : await api.post("/api/properties", body);
      onSaved(p);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.detail?.duplicates) {
        const dups = e.detail.duplicates as { label: string; differences: any[] }[];
        const ok = await confirm({
          title: "This looks like a property you already saved",
          body: (
            <>
              {dups.map((x, i) => (
                <div key={i}>
                  <p>
                    <strong>{x.label}</strong> has the same building/unit or identifier.
                    {x.differences.length ? " These identifiers differ:" : " The identifiers match."}
                  </p>
                  {x.differences.length > 0 && (
                    <OverwriteList items={x.differences.map((f: any) => ({ label: f.label, current: f.existing, new: f.new }))} />
                  )}
                </div>
              ))}
              <p className="small muted">Nothing is overwritten. Check which numbers are right before saving.</p>
            </>
          ),
          confirmLabel: "Save anyway as separate",
        });
        if (ok) save(true);
        return;
      }
      if (e instanceof ApiError && e.detail?.fields) setErrs(e.detail.fields);
      setErr(errorText(e));
    }
  }

  return (
    <div className="stack">
      <label className="field">
        <span className="lbl">Name for this property</span>
        <input value={d.label} placeholder="e.g. Unit 907, Example Tower" onChange={(e) => setD({ ...d, label: e.target.value })} />
      </label>
      <div>
        <span className="lbl">Usage</span>
        <Choice
          name="pusage"
          label="Property usage"
          value={d.fields.property_usage as any}
          onChange={(v) => setField("property_usage", v)}
          options={[
            { value: "residential", label: "Residential" },
            { value: "commercial", label: "Commercial" },
            { value: "industrial", label: "Industrial" },
          ]}
        />
      </div>
      <div className="grid2">
        {PROP_KEYS.map((k) => (
          <label className="field" key={k}>
            <span className="lbl">{FIELD[k].label}</span>
            <input
              className={errs[k] ? "invalid" : ""}
              value={d.fields[k] || ""}
              placeholder={FIELD[k].placeholder}
              inputMode={k === "area_sqm" ? "decimal" : undefined}
              onChange={(e) => setField(k, e.target.value)}
            />
            {errs[k] && <div className="err">{errs[k]}</div>}
          </label>
        ))}
      </div>
      <div>
        <span className="lbl">Furnishing</span>
        <Choice name="pfurn" label="Furnishing" value={d.furnishing as any} onChange={(v) => setD({ ...d, furnishing: v })} options={FURNISHING_OPTIONS as any} />
      </div>
      <details>
        <summary>Utilities and providers (optional)</summary>
        <RowsEditor rows={d.utilities} cols={UTIL_COLS} onChange={(utilities) => setD({ ...d, utilities })} addLabel="Add utility" empty="None listed. No provider is assumed." blank={() => ({ service: "", provider: "", responsible: "" })} />
      </details>
      <details>
        <summary>Keys and access devices (optional)</summary>
        <RowsEditor rows={d.keys} cols={[{ key: "item", label: "Item", placeholder: "e.g. Main door key" }, { key: "qty", label: "Qty", type: "number" }]} onChange={(keys) => setD({ ...d, keys })} addLabel="Add key / device" empty="None listed." blank={() => ({ item: "", qty: "" })} />
      </details>
      <details>
        <summary>Inventory: items, fixtures and appliances (optional)</summary>
        <p className="small muted">Works for unfurnished units too (e.g. appliances or fixtures). There's no pre-filled list.</p>
        <RowsEditor rows={d.inventory} cols={[{ key: "item", label: "Item" }, { key: "qty", label: "Qty", type: "number" }, { key: "condition", label: "Condition" }]} onChange={(inventory) => setD({ ...d, inventory })} addLabel="Add item" empty="No items." blank={() => ({ item: "", qty: "", condition: "" })} />
      </details>
      <label className="field">
        <span className="lbl">Condition notes (optional)</span>
        <textarea value={d.handover_notes} onChange={(e) => setD({ ...d, handover_notes: e.target.value })} />
        <div className="help">Record only what has been checked. The app never states that a handover took place.</div>
      </label>
      {err && <div className="notice bad">{err}</div>}
      <p className="small muted">Drafts keep their own copy, so editing this later won't change existing drafts.</p>
      <div className="row end">
        <button onClick={onCancel}>Cancel</button>
        <button className="primary" onClick={() => save(false)}>
          Save property
        </button>
      </div>
    </div>
  );
}

export default function PropertiesPage() {
  const [rows, setRows] = useState<PropertyProfile[] | null>(null);
  const [editing, setEditing] = useState<PropertyProfile | "new" | null>(null);
  const toast = useToast();
  const confirm = useConfirm();
  const load = () => api.get("/api/properties").then(setRows).catch((e) => toast({ text: errorText(e), bad: true }));
  useEffect(() => {
    load();
  }, []);
  async function remove(p: PropertyProfile) {
    if (!(await confirm({ title: "Delete this property?", body: <p>{p.data.label} will be removed. Existing drafts keep their own copy.</p>, confirmLabel: "Delete", danger: true }))) return;
    await api.del(`/api/properties/${p.id}`);
    toast({ text: "Property deleted." });
    load();
  }
  return (
    <div>
      <div className="row between">
        <div>
          <h1>Properties</h1>
          <p className="muted small" style={{ marginTop: 0 }}>Optional saved units you can reuse in drafts.</p>
        </div>
        <button className="primary" onClick={() => setEditing("new")}>
          ＋ Add property
        </button>
      </div>
      <div className="card">
        {rows === null && <p className="muted">Loading…</p>}
        {rows?.length === 0 && <p className="muted">No saved properties yet.</p>}
        {rows?.map((p) => (
          <div key={p.id} className="list-item">
            <div className="grow">
              <div className="title">{p.data.label}</div>
              <div className="small muted">
                {[p.data.fields.property_type, p.data.fields.location, p.data.furnishing !== "unknown" ? p.data.furnishing.replace("_", " ") : null]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </div>
            <button className="small" onClick={() => setEditing(p)}>
              Edit
            </button>
            <button className="small danger" onClick={() => remove(p)}>
              Delete
            </button>
          </div>
        ))}
      </div>
      {editing && (
        <Modal title={editing === "new" ? "Add property" : "Edit property"} onClose={() => setEditing(null)}>
          <PropertyForm
            initial={editing === "new" ? undefined : editing}
            onCancel={() => setEditing(null)}
            onSaved={() => {
              setEditing(null);
              toast({ text: "Saved." });
              load();
            }}
          />
        </Modal>
      )}
    </div>
  );
}
