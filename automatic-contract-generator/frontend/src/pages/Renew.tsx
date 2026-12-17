import { useMemo, useState } from "react";
import { api } from "../api";
import { go } from "../App";
import { errorText, useToast } from "../components/ui";
import { isCreated, kindLabel, progressText, useContracts } from "./Contracts";

/** Start a renewal of a created contract: a new linked contract; the original is not changed. */
export async function startRenewal(id: string, toast: ReturnType<typeof useToast>) {
  try {
    const d = await api.post(`/api/drafts/${id}/duplicate`);
    toast({ text: "Renewal copy created. Update the dates and amounts, then review and create it.", info: true });
    go(`/draft/${d.id}/${d.flow === "quick" ? "details" : "terms"}`);
    return true;
  } catch (e) {
    toast({ text: errorText(e), bad: true });
    return false;
  }
}

export default function RenewPage() {
  const { rows } = useContracts();
  const toast = useToast();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const done = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (rows || []).filter(isCreated).filter((r) => !t || r.title.toLowerCase().includes(t));
  }, [rows, q]);

  async function renew(id: string) {
    setBusy(id);
    if (!(await startRenewal(id, toast))) setBusy(null);
  }

  return (
    <div>
      <h1>Renew a contract</h1>
      <p className="muted" style={{ marginTop: 0 }}>
        Choose the original contract. The original stays unchanged; the renewal is a new contract.
      </p>
      <div className="card">
        <label className="field" style={{ marginBottom: 12 }}>
          <span className="lbl">Find a contract</span>
          <input type="search" placeholder="Tenant, owner, building or unit" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        {rows === null && <p className="muted">Loading…</p>}
        {rows && done.length === 0 && (
          <p className="muted small">{q ? "No contract matches that." : "Contracts you create appear here, ready to renew."}</p>
        )}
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
