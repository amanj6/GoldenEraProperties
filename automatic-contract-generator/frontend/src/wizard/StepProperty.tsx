import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import RowsEditor from "../components/RowsEditor";
import { Choice, errorText, Modal, OverwriteList, useConfirm, useToast } from "../components/ui";
import { FURNISHING_OPTIONS, PropertyForm, UTIL_COLS } from "../pages/Properties";
import type { PropertyProfile } from "../types";
import { useWizard } from "./ctx";
import FieldInput from "./FieldInput";

/** Choose a saved property to copy in, or save this one for reuse. */
export function SavedPropertyPicker() {
  const { draft, action } = useWizard();
  const toast = useToast();
  const confirm = useConfirm();
  const [props, setProps] = useState<PropertyProfile[]>([]);
  const [sel, setSel] = useState("");
  const [saving, setSaving] = useState(false);
  const load = () => api.get("/api/properties").then(setProps).catch(() => {});
  useEffect(() => {
    load();
  }, []);
  const pr = draft.data.property;

  async function apply() {
    const run = (overwrite: boolean) =>
      action((revision, id) => api.post(`/api/drafts/${id}/apply-property`, { revision, property_id: sel, overwrite }));
    try {
      let res;
      try {
        res = await run(false);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409 && e.detail?.overwrites) {
          const ok = await confirm({
            title: "The saved property differs from this draft",
            body: (
              <>
                <OverwriteList items={e.detail.overwrites} />
                <p className="small muted">Check which numbers are right. Nothing changes unless you choose Replace.</p>
              </>
            ),
            confirmLabel: "Replace",
          });
          if (!ok) return;
          res = await run(true);
        } else throw e;
      }
      const undo = res.undo_data;
      toast({
        text: "Property details copied in. Review them below.",
        action: { label: "Undo", fn: () => action((revision, id) => api.put(`/api/drafts/${id}`, { revision, data: undo })).catch((x) => toast({ text: errorText(x), bad: true })) },
      });
      setSel("");
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  const initialProfile = {
    data: {
      label: "",
      fields: Object.fromEntries(
        ["property_usage", "plot_no", "makani_no", "building_name", "property_no", "property_type", "area_sqm", "location", "dewa_premises_no"]
          .map((k) => [k, draft.data.fields[k]?.v || ""])
          .filter(([, v]) => v)
      ),
      furnishing: pr.furnishing,
      utilities: pr.utilities,
      keys: pr.keys,
      inventory: draft.data.inventory.items.map(({ item, qty, condition }) => ({ item, qty: String(qty ?? ""), condition })),
      handover_notes: pr.handover_notes,
    },
  };

  return (
    <>
        <div className="row" style={{ marginBottom: 12 }}>
          <select value={sel} onChange={(e) => setSel(e.target.value)} style={{ flex: 1, minWidth: 180 }} aria-label="Saved property">
            <option value="">{props.length ? "Use a saved property…" : "No saved properties yet"}</option>
            {props.map((p) => (
              <option key={p.id} value={p.id}>
                {p.data.label}
              </option>
            ))}
          </select>
          <button onClick={apply} disabled={!sel}>
            Use
          </button>
          <button className="ghost small" onClick={() => setSaving(true)}>
            Save as property
          </button>
        </div>
        {pr.profile_label && <p className="small muted">Copied from saved property “{pr.profile_label}”. You can edit anything here; the saved property is not changed.</p>}
      {saving && (
        <Modal title="Save as a reusable property" onClose={() => setSaving(false)}>
          <PropertyForm
            initial={initialProfile as any}
            onCancel={() => setSaving(false)}
            onSaved={() => {
              setSaving(false);
              toast({ text: "Property saved for reuse." });
              load();
            }}
          />
        </Modal>
      )}
    </>
  );
}

export default function StepProperty() {
  const { draft, update, setField } = useWizard();
  const pr = draft.data.property;
  const usage = draft.data.fields.property_usage?.v;
  return (
    <div>
      <div className="card">
        <h2>Property</h2>
        <SavedPropertyPicker />
        <div className="field" style={{ marginBottom: 14 }}>
          <span className="lbl">
            Property usage (tick one)

          </span>
          <Choice
            id="f-property_usage"
            name="usage"
            label="Property usage"
            value={usage}
            onChange={(v) => setField("property_usage", v)}
            options={[
              { value: "residential", label: "Residential" },
              { value: "commercial", label: "Commercial" },
              { value: "industrial", label: "Industrial" },
            ]}
          />
        </div>
        <div className="grid2">
          <FieldInput fkey="building_name" />
          <FieldInput fkey="property_no" />
          <FieldInput fkey="property_type" />
          <FieldInput fkey="area_sqm" />
          <FieldInput fkey="location" />
          <FieldInput fkey="plot_no" help="Plot, Makani and DEWA numbers are separate. Leading zeros are kept." />
          <FieldInput fkey="makani_no" />
          <FieldInput fkey="dewa_premises_no" />
        </div>
      </div>
      <div className="card stack">
        <h2>Furnishing, utilities and keys</h2>
        <p className="small muted" style={{ margin: 0 }}>These aren't on the form. They're used in the addendum only if you choose.</p>
        <div>
          <span className="lbl">Furnishing</span>
          <Choice id="f-furnishing" name="furn" label="Furnishing" value={pr.furnishing} onChange={(v) => update((d) => void (d.property.furnishing = v as any))} options={FURNISHING_OPTIONS as any} />
          {pr.furnishing === "unknown" && <div className="help">Not confirmed yet. The addendum won't describe the unit as furnished or unfurnished until you choose.</div>}
        </div>
        <details open={pr.utilities.length > 0}>
          <summary>Utilities and providers ({pr.utilities.length})</summary>
          <RowsEditor rows={pr.utilities} cols={UTIL_COLS} onChange={(rows) => update((d) => void (d.property.utilities = rows))} addLabel="Add utility" empty="None listed. No provider is assumed." blank={() => ({ service: "", provider: "", responsible: "" })} />
        </details>
        <details open={pr.keys.length > 0}>
          <summary>Keys and access devices issued ({pr.keys.length})</summary>
          <RowsEditor rows={pr.keys} cols={[{ key: "item", label: "Item", placeholder: "e.g. Parking remote" }, { key: "qty", label: "Qty", type: "number" }]} onChange={(rows) => update((d) => void (d.property.keys = rows))} addLabel="Add key / device" empty="None listed." blank={() => ({ item: "", qty: "" })} />
        </details>
        <label className="field">
          <span className="lbl">Condition notes (optional)</span>
          <textarea value={pr.handover_notes} onChange={(e) => update((d) => void (d.property.handover_notes = e.target.value))} />
          <div className="help">Printed under the inventory only if you include an inventory. Never states that a handover took place.</div>
        </label>
      </div>
    </div>
  );
}
