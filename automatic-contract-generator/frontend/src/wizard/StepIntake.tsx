import { useRef, useState } from "react";
import { api, ApiError } from "../api";
import { errorText, useToast } from "../components/ui";
import { FIELD, type Suggestion } from "../types";
import { useWizard } from "./ctx";
import { SuggestionCard } from "./FieldInput";

const DOC_TYPES = [
  { value: "emirates_id", label: "Emirates ID", party: true },
  { value: "passport", label: "Passport or ID card (other country)", party: true },
  { value: "trade_licence", label: "Trade licence", party: true },
  { value: "title_deed", label: "Title deed", party: false },
  { value: "ejari", label: "Ejari certificate", party: false },
  { value: "tenancy_contract", label: "Earlier tenancy contract", party: false },
  { value: "other", label: "Other (show text only)", party: false },
];

export function IntakeChoice({ onStart, busy, ocr }: { onStart: (m: "manual" | "upload") => void; busy: boolean; ocr: boolean }) {
  const [mode, setMode] = useState<"manual" | "upload">("manual");
  const opts = [
    { v: "manual" as const, t: "Type it in", d: "Enter the details by hand. Saved people and properties can fill parts for you." },
    {
      v: "upload" as const,
      t: "Start from documents",
      d: "Upload or photograph IDs, passports, a title deed, an Ejari certificate or an earlier contract. You check each value, then type anything they don't cover.",
    },
  ];
  return (
    <div className="stack">
      <p className="small muted" style={{ margin: 0 }}>How do you want to fill it in?</p>
      <div className="option-cards">
        {opts.map((o) => (
          <button key={o.v} className={"option-card" + (mode === o.v ? " on" : "")} onClick={() => setMode(o.v)} aria-pressed={mode === o.v}>
            <strong>{o.t}</strong>
            <span className="small muted">{o.d}</span>
          </button>
        ))}
      </div>
      {!ocr && mode !== "manual" && (
        <div className="notice warn">Text recognition isn't installed on this server yet, so uploads can't be read. You can still type everything.</div>
      )}
      <div className="row end">
        <button className="primary" disabled={busy} onClick={() => onStart(mode)}>
          {busy ? "Creating…" : "Start the contract"}
        </button>
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        The draft is saved to your account once you start it, so you can carry on from the other device.
      </p>
    </div>
  );
}

interface Result {
  id: string;
  name: string;
  status: string;
  message?: string;
  pages?: number;
  methods?: string[];
  found?: number;
  text?: { page: number; method: string; lines: { text: string; conf: number }[] }[];
}

export function DocumentIntake() {
  const { draft, action, status } = useWizard();
  const toast = useToast();
  const [docType, setDocType] = useState("emirates_id");
  const [role, setRole] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [phase, setPhase] = useState<"" | "uploading" | "reading">("");
  const [results, setResults] = useState<Result[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const cam = useRef<HTMLInputElement>(null);
  const pick = useRef<HTMLInputElement>(null);
  const party = DOC_TYPES.find((d) => d.value === docType)!.party;
  const ready = !party || role !== "";

  async function send(files: FileList | null) {
    if (!files || files.length === 0) return;
    setErr(null);
    const form = new FormData();
    form.append("doc_type", docType);
    form.append("role", party ? role : "");
    for (const f of Array.from(files)) form.append("files", f, f.name);
    setPhase("uploading");
    setProgress(0);
    try {
      const res = await action((_rev, id) =>
        api.upload(`/api/drafts/${id}/documents`, form, (p) => {
          setProgress(p);
          if (p >= 100) setPhase("reading");
        })
      );
      setResults((r) => [...res.results, ...r]);
      const found = res.results.reduce((n: number, x: Result) => n + (x.found || 0), 0);
      toast({ text: found ? `Found ${found} possible value(s). Check each one below.` : "Nothing could be matched. You can type the details instead." });
    } catch (e) {
      setErr(e instanceof ApiError ? errorText(e) : "The upload failed. Check the connection and try again.");
    } finally {
      setPhase("");
      setProgress(null);
    }
  }

  const sugg = draft.data.suggestions.filter((s) => s.status === "pending");
  const byField = new Map<string, Suggestion[]>();
  for (const s of sugg) byField.set(s.field, [...(byField.get(s.field) || []), s]);

  return (
    <div className="stack">
      <div className="card stack">
        <h2>Add a document</h2>
        <p className="small muted" style={{ margin: 0 }}>
          Read on this app's own server, never sent to an outside service. The file is deleted once it's been read. Only English text is
          collected: Arabic is ignored. Every value found is a suggestion you check; nothing fills in by itself.
        </p>
        {!status.ocr_available && <div className="notice warn">Text recognition (Tesseract) isn't installed on the server. Type the details instead.</div>}
        <div className="grid2">
          <label className="field">
            <span className="lbl">What is it?</span>
            <select value={docType} onChange={(e) => setDocType(e.target.value)}>
              {DOC_TYPES.map((d) => (
                <option key={d.value} value={d.value}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          {party && (
            <label className="field">
              <span className="lbl">Whose document?</span>
              <select value={role} onChange={(e) => setRole(e.target.value)} className={role ? "" : "invalid"}>
                <option value="">Choose…</option>
                <option value="owner">Owner</option>
                <option value="lessor">Lessor</option>
                <option value="tenant">Tenant</option>
              </select>
              <div className="help">Details only go to this person's fields.</div>
            </label>
          )}
        </div>
        <div className="row">
          <button className="primary" disabled={!ready || !!phase || !status.ocr_available} onClick={() => cam.current?.click()}>
            📷 Take photo
          </button>
          <button disabled={!ready || !!phase || !status.ocr_available} onClick={() => pick.current?.click()}>
            Choose files (PDF, JPEG, PNG)
          </button>
          <input ref={cam} type="file" accept="image/jpeg,image/png" capture="environment" hidden onChange={(e) => (send(e.target.files), (e.target.value = ""))} />
          <input ref={pick} type="file" accept="application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png" multiple hidden onChange={(e) => (send(e.target.files), (e.target.value = ""))} />
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          Up to 15 MB per file and 8 pages per PDF. Hold the phone flat over the document in good light. Rotated photos are straightened automatically.
        </p>
        {phase && (
          <div>
            <div className="small">{phase === "uploading" ? `Uploading… ${progress ?? 0}%` : "Reading the text… this can take up to a minute."}</div>
            <div className="progress">
              <div style={{ width: `${phase === "reading" ? 100 : progress ?? 0}%` }} />
            </div>
          </div>
        )}
        {err && <div className="notice bad">{err} Your draft is unchanged.</div>}
        {results.map((r) => (
          <div key={r.id} className={"notice " + (r.status === "done" ? "info" : "bad")}>
            <strong>{r.name}</strong>:{" "}
            {r.status === "done"
              ? `${r.pages} page(s) read (${(r.methods || []).map((m) => (m === "pdf-text" ? "digital text" : "OCR")).join(", ")}), ${r.found} value(s) found.`
              : r.message}
            {r.text && (
              <details>
                <summary className="small">Show the text that was read</summary>
                {r.text.map((p) => (
                  <div key={p.page} className="small mono" style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>
                    <div className="muted">Page {p.page}</div>
                    {p.lines.map((l, i) => (
                      <div key={i} style={{ color: l.conf < 0.75 ? "#9a5b00" : undefined }}>
                        {l.text}
                      </div>
                    ))}
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
        {draft.data.uploads.length > 0 && (
          <p className="small muted" style={{ margin: 0 }}>
            Documents read for this draft: {draft.data.uploads.map((u: any) => u.name).join(", ")} (files not kept).
          </p>
        )}
      </div>
      <div className="card">
        <h2>Suggestions to check ({sugg.length})</h2>
        {sugg.length === 0 && <p className="small muted">No suggestions waiting. Values you've used appear in the steps that follow, marked with their source.</p>}
        {[...byField.entries()].map(([field, list]) => {
          const cur = draft.data.fields[field]?.v;
          const vals = new Set(list.map((s) => JSON.stringify(s.value)));
          if (cur !== null && cur !== undefined && cur !== "") vals.add(JSON.stringify(cur));
          const conflict = vals.size > 1;
          return (
            <div key={field} style={{ marginBottom: 14 }}>
              {conflict && (
                <div className="notice warn small">
                  <strong>{FIELD[field].label}</strong>: the documents disagree{cur ? ` (the draft has “${cur}”)` : ""}. Choose the right one; nothing is replaced
                  without asking.
                </div>
              )}
              {list.map((s) => (
                <SuggestionCard key={s.id} s={s} conflict={conflict} />
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function StepIntake() {
  const { draft, update } = useWizard();
  const mode = draft.data.intake_mode;
  return (
    <div className="stack">
      <div className="card tight row between">
        <span className="small">
          Starting from: <strong>{mode === "manual" ? "typing in" : "documents"}</strong>
        </span>
        {mode === "manual" && (
          <button className="small" onClick={() => update((d) => void (d.intake_mode = "upload"))}>
            Add documents too
          </button>
        )}
      </div>
      {mode === "manual" ? (
        <p className="muted">You're typing the details in. Go to the next step, or add documents if you have them.</p>
      ) : (
        <DocumentIntake />
      )}
    </div>
  );
}
