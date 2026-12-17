import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { startKeptRenewal, type Kept } from "../renew/KeptContract";
import { go } from "../App";
import { errorText, useToast } from "../components/ui";
import { isCreated, kindLabel, progressText, useContracts } from "./Contracts";

/** Start a renewal of a created contract: a new linked contract; the original is not changed. */
export async function startRenewal(id: string, toast: ReturnType<typeof useToast>) {
  try {
    const d = await api.post(`/api/drafts/${id}/renew`);
    go(`/draft/${d.id}/renewal`);
    return true;
  } catch (e) {
    toast({ text: errorText(e), bad: true });
    return false;
  }
}

export function useKept() {
  const [kept, setKept] = useState<Kept[] | null>(null);
  const load = () =>
    api
      .get("/api/contracts")
      .then(setKept)
      .catch(() => setKept([]));
  useEffect(() => {
    load();
  }, []);
  return { kept, loadKept: load };
}

/** Upload an old contract (PDF or photos of its pages), keep it unchanged and start its renewal. */
function UploadOld() {
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [pct, setPct] = useState<number | null>(null);
  const [step, setStep] = useState("");

  async function send(files: FileList | null) {
    if (!files || files.length === 0) return;
    const form = new FormData();
    Array.from(files).forEach((f) => form.append("files", f));
    setPct(0);
    setStep("Uploading…");
    try {
      const rec = await api.upload("/api/contracts/upload", form, (p) => {
        setPct(p);
        if (p >= 100) setStep("Reading the contract…");
      });
      setStep("Making the renewal copy…");
      if (!(await startKeptRenewal(rec.id, toast))) go(`/kept/${rec.id}`);
    } catch (e) {
      toast({ text: errorText(e), bad: true, sticky: true });
    } finally {
      setPct(null);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="card stack">
      <h2 style={{ margin: 0 }}>Upload an old contract</h2>
      <p className="small muted" style={{ margin: 0 }}>
        One PDF, or photos of each page in order. Up to 12 pages and 25 MB. It is kept exactly as uploaded; the renewal is a copy with new dates and amounts.
      </p>
      <input
        ref={input}
        type="file"
        multiple
        accept="application/pdf,image/jpeg,image/png,image/heic,image/heif,image/webp,image/avif,.pdf,.heic,.heif"
        style={{ display: "none" }}
        onChange={(e) => send(e.target.files)}
      />
      <div className="row">
        <button className="primary big" disabled={pct !== null} onClick={() => input.current?.click()}>
          {pct === null ? "Choose the PDF or photos" : `${step}${pct < 100 ? ` ${pct}%` : ""}`}
        </button>
      </div>
    </div>
  );
}

export default function RenewPage() {
  const { rows } = useContracts();
  const { kept } = useKept();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const done = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (rows || []).filter(isCreated).filter((r) => !t || r.title.toLowerCase().includes(t));
  }, [rows, q]);
  const keptDone = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (kept || [])
      .filter((k) => k.kind === "uploaded" || k.confirmed_at)
      .filter((k) => !t || k.title.toLowerCase().includes(t));
  }, [kept, q]);
  const [busyKept, setBusyKept] = useState<string | null>(null);

  async function renew(id: string) {
    setBusy(id);
    if (!(await startRenewal(id, toast))) setBusy(null);
  }

  return (
    <div>
      <h1>Renew a contract</h1>
      <p className="muted" style={{ marginTop: 0 }}>
        Choose the original contract, or upload it. The original stays unchanged; the renewal is a new contract.
      </p>
      <UploadOld />
      <div className="card">
        <label className="field" style={{ marginBottom: 12 }}>
          <span className="lbl">Find a contract</span>
          <input type="search" placeholder="Tenant, owner, building or unit" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        {(rows === null || kept === null) && done.length + keptDone.length === 0 && <p className="muted">Loading…</p>}
        {rows && kept && done.length === 0 && keptDone.length === 0 && (
          <p className="muted small">{q ? "No contract matches that." : "Contracts you create or upload appear here, ready to renew."}</p>
        )}
        {keptDone.map((k) => (
          <div key={k.id} className="list-item">
            <div className="grow" style={{ minWidth: 0 }}>
              <div className="title">{k.title}</div>
              <div className="small muted">{k.kind === "uploaded" ? "Uploaded contract" : "Renewed from an upload"}</div>
            </div>
            <button
              className="primary small"
              disabled={!!busyKept || !!busy}
              aria-label={`Renew ${k.title}`}
              onClick={async () => {
                setBusyKept(k.id);
                if (!(await startKeptRenewal(k.id, toast))) setBusyKept(null);
              }}
            >
              {busyKept === k.id ? "Copying…" : "Renew"}
            </button>
          </div>
        ))}
        {done.map((r) => (
          <div key={r.id} className="list-item">
            <div className="grow" style={{ minWidth: 0 }}>
              <div className="title">{r.title}</div>
              <div className="small muted">
                {kindLabel(r)} · {progressText(r.progress)}
              </div>
            </div>
            <button className="primary small" disabled={!!busy} onClick={() => renew(r.id)} aria-label={`Renew ${r.title}`}>
              {busy === r.id ? "Copying…" : "Renew"}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
