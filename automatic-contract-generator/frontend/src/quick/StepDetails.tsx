import { useState } from "react";
import AddDocument, { type DocPreset } from "../components/AddDocument";
import { Choice, Modal } from "../components/ui";
import { formatAED, formatDate } from "../format";
import { useWizard } from "../wizard/ctx";
import FieldInput from "../wizard/FieldInput";
import { KindChoice, PartyFields, ProfilePicker, SameAsOwner, usePeople } from "../wizard/StepParties";
import { SavedPropertyPicker } from "../wizard/StepProperty";
import { paymentText } from "../wizard/StepTerms";
import { suggestEndDate } from "../wizard/termHelpers";

/** A section of page 1, with its own "add a document" button beside the heading. */
function Group({ title, preset, children, note }: { title: string; preset?: DocPreset; children: React.ReactNode; note?: string }) {
  const { status } = useWizard();
  const [open, setOpen] = useState(false);
  return (
    <section className="card">
      <div className="group-head">
        <h2>{title}</h2>
        {preset && status.ocr_available && (
          <button className="camera-btn" onClick={() => setOpen(true)}>
            <span aria-hidden>📷</span> {preset.title}
          </button>
        )}
      </div>
      {note && <p className="small muted group-note">{note}</p>}
      {children}
      {open && preset && (
        <Modal title={preset.title} onClose={() => setOpen(false)}>
          <AddDocument preset={preset} onDone={() => setOpen(false)} />
        </Modal>
      )}
    </section>
  );
}

const PAYMENT = [
  { value: "cheques", label: "Cheques" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "cash", label: "Cash" },
  { value: "custom", label: "Other" },
] as const;

export default function StepDetails() {
  const { draft, update, setField } = useWizard();
  const { people, load } = usePeople();
  const f = draft.data.fields;
  const p = draft.data.parties;
  const pay = draft.data.payment;
  const rent = f.annual_rent?.v;
  const value = f.contract_value?.v;
  const endSuggestion = suggestEndDate(f.start_date?.v || "");
  const setPay = (patch: any) =>
    update((d) => {
      Object.assign(d.payment, patch);
      d.fields.payment_mode = { v: paymentText(d.payment), src: { type: "manual", label: "Payment options" } };
    });

  return (
    <div>
      <Group
        title="Owner and lessor"
        preset={{ title: "Add owner's or lessor's ID", docTypes: ["emirates_id", "passport", "trade_licence"], roles: ["owner", "lessor"] }}
      >
        <ProfilePicker role="owner" people={people} onPeopleChanged={load} />
        <FieldInput fkey="owner_name" />
        <div style={{ margin: "16px 0" }}>
          <SameAsOwner />
        </div>
        {p.lessor_same_as_owner === false && (
          <>
            <KindChoice role="lessor" />
            <ProfilePicker role="lessor" people={people} onPeopleChanged={load} />
          </>
        )}
        <p className="small muted" style={{ marginTop: 0 }}>
          The lessor's ID number and contact details are printed on the form{p.lessor_same_as_owner ? " (here, the owner's)" : ""}.
        </p>
        <PartyFields role="lessor" />
      </Group>

      <Group title="Tenant" preset={{ title: "Add tenant's ID", docTypes: ["emirates_id", "passport", "trade_licence"], roles: ["tenant"] }}>
        <KindChoice role="tenant" />
        <ProfilePicker role="tenant" people={people} onPeopleChanged={load} />
        <PartyFields role="tenant" />
      </Group>

      <Group title="Property" preset={{ title: "Add title deed or Ejari", docTypes: ["title_deed", "ejari", "tenancy_contract", "other"] }}>
        <SavedPropertyPicker />
        <div className="field" style={{ marginBottom: 14 }}>
          <span className="lbl">Property usage</span>
          <Choice
            id="f-property_usage"
            name="usage"
            label="Property usage"
            value={f.property_usage?.v}
            onChange={(v) => setField("property_usage", v)}
            options={[
              { value: "residential", label: "Residential" },
              { value: "commercial", label: "Commercial" },
              { value: "industrial", label: "Industrial" },
            ]}
          />
        </div>
        <div className="grid2">
          <FieldInput fkey="property_no" />
          <FieldInput fkey="building_name" />
          <FieldInput fkey="location" />
          <FieldInput fkey="property_type" />
          <FieldInput fkey="area_sqm" />
          <FieldInput fkey="plot_no" help="Plot, Makani and DEWA numbers are separate. Leading zeros are kept." />
          <FieldInput fkey="makani_no" />
          <FieldInput fkey="dewa_premises_no" />
        </div>
      </Group>

      <Group title="Contract">
        <div className="grid3">
          <FieldInput fkey="contract_date" />
          <FieldInput fkey="start_date" />
          <div>
            <FieldInput fkey="end_date" />
            {endSuggestion && endSuggestion !== f.end_date?.v && (
              <button className="small ghost suggest-chip" onClick={() => setField("end_date", endSuggestion)}>
                Use {formatDate(endSuggestion)} (one year less a day)
              </button>
            )}
          </div>
        </div>
        <hr />
        <div className="grid3">
          <FieldInput fkey="annual_rent" />
          <div>
            <FieldInput fkey="contract_value" help="A separate figure on the form. It isn't worked out from the rent." />
            {typeof rent === "number" && rent !== value && (
              <button className="small ghost suggest-chip" onClick={() => setField("contract_value", rent)}>
                Copy annual rent ({formatAED(rent)})
              </button>
            )}
          </div>
          <FieldInput fkey="security_deposit" help="One value: printed on page 1 and in addendum clause 1." />
        </div>
        <hr />
        <span className="lbl">Mode of payment</span>
        <Choice name="paym" label="Mode of payment" value={pay.method} onChange={(v) => setPay({ method: v })} options={PAYMENT as any} />
        <div className="grid3" style={{ marginTop: 12 }}>
          {pay.method === "cheques" && (
            <label className="field">
              <span className="lbl">Number of cheques</span>
              <input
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
              <span className="lbl">Wording</span>
              <input value={pay.custom_text} maxLength={120} onChange={(e) => setPay({ custom_text: e.target.value })} />
            </label>
          )}
          <div style={{ gridColumn: pay.method === "cheques" || pay.method === "custom" ? "span 2" : "1 / -1" }}>
            <FieldInput fkey="payment_mode" help="Printed exactly as shown. You can edit it." />
          </div>
        </div>
      </Group>
    </div>
  );
}
