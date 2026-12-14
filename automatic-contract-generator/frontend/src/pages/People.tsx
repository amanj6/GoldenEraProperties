import { Fragment } from "react";
import { IdTypePicker, type IdKind } from "../components/IdType";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { Choice, errorText, Modal, useConfirm, useToast } from "../components/ui";
import type { PersonProfile } from "../types";

const PERSON_FIELDS: { key: string; label: string; type?: string; companyOnly?: boolean; personOnly?: boolean; hint?: string }[] = [
  { key: "name", label: "Full name (as on the ID / licence)" },
  { key: "emirates_id", label: "ID number", hint: "For a company, the signatory's ID if you use one." },
  { key: "licence_no", label: "Trade licence no.", companyOnly: true },
  { key: "licensing_authority", label: "Licensing authority", companyOnly: true },
  { key: "email", label: "Email", type: "email" },
  { key: "phone", label: "Phone", type: "tel" },
  { key: "notes", label: "Private notes (not printed)" },
];

export function PersonForm({
  initial,
  onSaved,
  onCancel,
}: {
  initial?: PersonProfile | { kind: "person" | "company"; data: Record<string, string> };
  onSaved: (p: PersonProfile) => void;
  onCancel: () => void;
}) {
  const [kind, setKind] = useState<"person" | "company">(initial?.kind || "person");
  const [data, setData] = useState<Record<string, string>>({ ...(initial?.data || {}) });
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const id = initial && "id" in initial ? initial.id : null;

  async function save() {
    setErr(null);
    setErrs({});
    try {
      const p = id ? await api.put(`/api/people/${id}`, { kind, data }) : await api.post("/api/people", { kind, data });
      onSaved(p);
    } catch (e) {
      if (e instanceof ApiError && e.detail?.fields) setErrs(e.detail.fields);
      setErr(errorText(e));
    }
  }

  return (
    <div className="stack">
      <Choice
        name="pkind"
        label="Person or company"
        value={kind}
        onChange={setKind}
        options={[
          { value: "person", label: "Individual" },
          { value: "company", label: "Company" },
        ]}
      />
      {PERSON_FIELDS.filter((f) => !(f.companyOnly && kind !== "company")).map((f) => (
        <Fragment key={f.key}>
        {f.key === "emirates_id" && (
          <IdTypePicker
            name="person"
            value={{ type: (data.id_type as IdKind) || "emirates_id", doc: (data.id_doc as any) || "passport", country: data.id_country || "" }}
            onChange={(v) => setData({ ...data, id_type: v.type, id_doc: v.doc, id_country: v.country })}
          />
        )}
        <label className="field">
          <span className="lbl">
            {kind === "company" && f.key === "name"
              ? "Company name (as on the licence)"
              : f.key === "emirates_id"
                ? data.id_type === "other" ? "Passport / ID number" : "Emirates ID number"
                : f.label}
          </span>
          <input
            type={f.type || "text"}
            className={errs[f.key] ? "invalid" : ""}
            value={data[f.key] || ""}
            onChange={(e) => setData({ ...data, [f.key]: e.target.value })}
          />
          {f.key === "emirates_id" && data.id_type !== "other" && <div className="help">784-YYYY-NNNNNNN-N</div>}
          {f.hint && <div className="help">{f.hint}</div>}
          {errs[f.key] && <div className="err">{errs[f.key]}</div>}
        </label>
        </Fragment>
      ))}
      {err && <div className="notice bad">{err}</div>}
      <p className="small muted">
        Changing a saved person later never changes drafts that already used these details.
      </p>
      <div className="row end">
        <button onClick={onCancel}>Cancel</button>
        <button className="primary" onClick={save}>
          Save person
        </button>
      </div>
    </div>
  );
}

export default function PeoplePage() {
  const [rows, setRows] = useState<PersonProfile[] | null>(null);
  const [editing, setEditing] = useState<PersonProfile | "new" | null>(null);
  const toast = useToast();
  const confirm = useConfirm();
  const load = () => api.get("/api/people").then(setRows);
  useEffect(() => {
    load();
  }, []);

  async function remove(p: PersonProfile) {
    if (
      !(await confirm({
        title: "Delete this person?",
        body: <p>{p.data.name} will be removed from your saved people. Existing drafts keep their own copy.</p>,
        confirmLabel: "Delete",
        danger: true,
      }))
    )
      return;
    await api.del(`/api/people/${p.id}`);
    toast({ text: "Person deleted." });
    load();
  }

  return (
    <div>
      <div className="row between">
        <div>
          <h1>People</h1>
          <p className="muted small" style={{ marginTop: 0 }}>
            Owners, lessors and tenants you can reuse. Pick them in a draft for any role.
          </p>
        </div>
        <button className="primary" onClick={() => setEditing("new")}>
          ＋ Add person
        </button>
      </div>
      <div className="card">
        {rows === null && <p className="muted">Loading…</p>}
        {rows?.length === 0 && (
          <p className="muted">
            No saved people yet. Add yourself (for example, Yash) and the people you work with. Nothing is pre-filled.
          </p>
        )}
        {rows?.map((p) => (
          <div key={p.id} className="list-item">
            <div className="grow">
              <div className="title">{p.data.name}</div>
              <div className="small muted">
                {p.kind === "company" ? "Company" : "Individual"}
                {p.data.email ? ` · ${p.data.email}` : ""}
                {p.data.phone ? ` · ${p.data.phone}` : ""}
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
        <Modal title={editing === "new" ? "Add person" : "Edit person"} onClose={() => setEditing(null)}>
          <PersonForm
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
