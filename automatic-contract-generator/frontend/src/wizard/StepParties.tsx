import { IdTypePicker } from "../components/IdType";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { Choice, errorText, Modal, OverwriteList, useConfirm, useToast } from "../components/ui";
import { PersonForm } from "../pages/People";
import type { PersonProfile } from "../types";
import { useWizard } from "./ctx";
import FieldInput from "./FieldInput";

type Role = "owner" | "lessor" | "tenant";

export function ProfilePicker({ role, people, onPeopleChanged }: { role: Role; people: PersonProfile[]; onPeopleChanged: () => void }) {
  const { action, draft } = useWizard();
  const toast = useToast();
  const confirm = useConfirm();
  const [sel, setSel] = useState("");
  const applied = draft.data.parties.applied?.[role];

  async function apply() {
    if (!sel) return;
    const run = (overwrite: boolean) =>
      action((revision, id) => api.post(`/api/drafts/${id}/apply-person`, { revision, role, person_id: sel, overwrite }));
    try {
      let res;
      try {
        res = await run(false);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409 && e.detail?.overwrites) {
          const ok = await confirm({
            title: "Replace the details already entered?",
            body: <OverwriteList items={e.detail.overwrites} />,
            confirmLabel: "Replace",
          });
          if (!ok) return;
          res = await run(true);
        } else throw e;
      }
      const undo = res.undo_data;
      toast({
        text: res.applied_fields.length ? `Filled in ${res.applied_fields.length} detail${res.applied_fields.length === 1 ? "" : "s"} for the ${role}.` : "Nothing new to fill in.",
        action: res.applied_fields.length
          ? { label: "Undo", fn: () => action((revision, id) => api.put(`/api/drafts/${id}`, { revision, data: undo })).catch((x) => toast({ text: errorText(x), bad: true })) }
          : undefined,
      });
      setSel("");
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  return (
    <div className="row" style={{ marginBottom: 12 }}>
      <select value={sel} onChange={(e) => setSel(e.target.value)} style={{ flex: 1, minWidth: 180 }} aria-label={`Saved person for ${role}`}>
        <option value="">{people.length ? "Use a saved person…" : "No saved people yet"}</option>
        {people.map((p) => (
          <option key={p.id} value={p.id}>
            {p.data.name} {p.kind === "company" ? "(company)" : ""}
          </option>
        ))}
      </select>
      <button onClick={apply} disabled={!sel}>
        Use
      </button>
      <SaveAsPerson role={role} onSaved={onPeopleChanged} />
      {applied && <div className="small muted" style={{ width: "100%" }}>Copied from saved person “{applied.name}”. Later changes to that profile don't affect this draft.</div>}
    </div>
  );
}

function SaveAsPerson({ role, onSaved }: { role: Role; onSaved: () => void }) {
  const { draft } = useWizard();
  const [open, setOpen] = useState(false);
  const f = (k: string) => draft.data.fields[`${role}_${k}`]?.v || "";
  const kind = role === "owner" ? "person" : draft.data.parties[`${role}_kind` as "lessor_kind"];
  const initial = {
    kind,
    data: { name: f("name"), emirates_id: f("eid"),
      ...(role === "owner" ? {} : { id_type: (draft.data.parties as any)[`${role}_id_type`] || "emirates_id",
        id_doc: (draft.data.parties as any)[`${role}_id_doc`] || "passport",
        id_country: (draft.data.parties as any)[`${role}_id_country`] || "" }),
      email: f("email"), phone: f("phone"), licence_no: f("licence_no"), licensing_authority: f("licensing_authority") },
  };
  return (
    <>
      <button className="ghost small" onClick={() => setOpen(true)} disabled={!f("name")}>
        Save as person
      </button>
      {open && (
        <Modal title="Save as a reusable person" onClose={() => setOpen(false)}>
          <PersonForm
            initial={initial as any}
            onCancel={() => setOpen(false)}
            onSaved={() => {
              setOpen(false);
              onSaved();
            }}
          />
        </Modal>
      )}
    </>
  );
}

export function usePeople() {
  const [people, setPeople] = useState<PersonProfile[]>([]);
  const load = () => api.get("/api/people").then(setPeople).catch(() => {});
  useEffect(() => {
    load();
  }, []);
  return { people, load };
}

export function KindChoice({ role }: { role: "lessor" | "tenant" }) {
  const { draft, update } = useWizard();
  const p = draft.data.parties;
  return (
    <div style={{ marginBottom: 12 }}>
      <span className="lbl">The {role} is</span>
      <Choice
        name={`${role}-kind`}
        label={`${role} is a person or company`}
        value={p[`${role}_kind`]}
        onChange={(v) =>
          update((d) => {
            d.parties[`${role}_kind`] = v;
          })
        }
        options={[
          { value: "person", label: "An individual" },
          { value: "company", label: "A company" },
        ]}
      />
    </div>
  );
}

export function PartyFields({ role }: { role: "lessor" | "tenant" }) {
  const { draft, update } = useWizard();
  const p = draft.data.parties;
  const same = p.lessor_same_as_owner;
  {
    const company = p[`${role}_kind`] === "company";
    return (
      <div className="grid2">
        <FieldInput
          fkey={`${role}_name`}
          label={company ? `${role === "lessor" ? "Lessor" : "Tenant"} company name` : undefined}
          disabled={role === "lessor" && same === true}
          help={role === "lessor" && same === true ? "Same as the owner's name (change the answer above to edit separately)." : undefined}
        />
        <div style={{ gridColumn: "1 / -1" }}>
          <IdTypePicker
            name={role}
            value={{
              type: p[`${role}_id_type`] || "emirates_id",
              doc: p[`${role}_id_doc`] || "passport",
              country: p[`${role}_id_country`] || "",
            }}
            onChange={(v) =>
              update((d) => {
                d.parties[`${role}_id_type`] = v.type;
                d.parties[`${role}_id_doc`] = v.doc;
                d.parties[`${role}_id_country`] = v.country;
              })
            }
          />
        </div>
        <FieldInput
          fkey={`${role}_eid`}
          label={company ? (p[`${role}_id_type`] === "other" ? "Passport / ID no. of the signatory (if used)" : "Emirates ID of the signatory (if used)") : undefined}
        />
        {company && <FieldInput fkey={`${role}_licence_no`} />}
        {company && <FieldInput fkey={`${role}_licensing_authority`} />}
        <FieldInput fkey={`${role}_email`} />
        <FieldInput fkey={`${role}_phone`} />
      </div>
    );
  }
}

export function SameAsOwner() {
  const { draft, update } = useWizard();
  const same = draft.data.parties.lessor_same_as_owner;
  return (
    <>
      <span className="lbl">Is the lessor the same person or company as the owner?</span>
      <Choice
        id="f-lessor_same_as_owner"
        name="same"
        label="Is the lessor the same as the owner?"
        value={same === null ? null : same ? "yes" : "no"}
        onChange={(v) =>
          update((d) => {
            d.parties.lessor_same_as_owner = v === "yes";
            if (v === "yes") d.fields.lessor_name = { v: d.fields.owner_name.v, src: { type: "manual", label: "Same as owner" } };
          })
        }
        options={[
          { value: "yes", label: "Yes, same as owner" },
          { value: "no", label: "No, someone else" },
        ]}
      />
      {same === null && <div className="help">Please choose. The app doesn't assume.</div>}
    </>
  );
}

export default function StepParties() {
  const { people, load } = usePeople();

  return (
    <div>
      <div className="card">
        <h2>Owner</h2>
        <p className="small muted" style={{ marginTop: 0 }}>The form only asks for the owner's name.</p>
        <ProfilePicker role="owner" people={people} onPeopleChanged={load} />
        <FieldInput fkey="owner_name" />
      </div>
      <div className="card">
        <h2>Lessor</h2>
        <SameAsOwner />
        <hr />
        <KindChoice role="lessor" />
        <ProfilePicker role="lessor" people={people} onPeopleChanged={load} />
        <PartyFields role="lessor" />
      </div>
      <div className="card">
        <h2>Tenant</h2>
        <KindChoice role="tenant" />
        <ProfilePicker role="tenant" people={people} onPeopleChanged={load} />
        <PartyFields role="tenant" />
      </div>
    </div>
  );
}
