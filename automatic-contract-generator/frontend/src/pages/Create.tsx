import { useState } from "react";
import { api } from "../api";
import { go } from "../App";
import { errorText, useToast } from "../components/ui";
import { timeAgo } from "../format";
import { isCreated, kindLabel, progressText, useContracts } from "./Contracts";

export default function CreatePage() {
  const toast = useToast();
  const [creating, setCreating] = useState<string | null>(null);
  const { rows } = useContracts();
  const open = (rows || []).filter((r) => !isCreated(r)).slice(0, 4);

  async function start(flow: "quick" | "full") {
    setCreating(flow);
    try {
      const nd = await api.post("/api/drafts", { doc_type: "tenancy", flow });
      go(`/draft/${nd.id}/${flow === "quick" ? "details" : "intake"}`);
    } catch (e) {
      toast({ text: errorText(e), bad: true });
      setCreating(null);
    }
  }

  return (
    <div>
      <h1>Create a contract</h1>
      <div className="start-grid">
        <div className="stack">
          <button className="primary big start-btn quick-start" disabled={!!creating} onClick={() => void start("quick")}>
            <span className="quick-title">{creating === "quick" ? "Creating…" : "Quick contract"}</span>
            <span className="quick-sub">3 steps: contract details, addendum, review and download. Uses the standard addendum.</span>
          </button>
          <button className="start-btn flex-start" disabled={!!creating} onClick={() => void start("full")}>
            <span className="quick-title">{creating === "full" ? "Creating…" : "Flexible contract: more options"}</span>
            <span className="quick-sub">
              Choose your own terms, utilities, inventory, keys and payment schedule. Saved details and document reading still work.
            </span>
          </button>
          <p className="small muted" style={{ margin: 0 }}>
            Both save as you go, so you can finish on another device.
          </p>
        </div>
        <section className="card">
          <h2>Continue a draft</h2>
          {rows === null && <p className="muted">Loading…</p>}
          {rows && open.length === 0 && <p className="muted small">No drafts in progress.</p>}
          {open.map((r) => (
            <button key={r.id} className="list-button" onClick={() => go(`/draft/${r.id}`)}>
              <span className="title">{r.title}</span>
              <span className="small muted">
                {kindLabel(r)} · {progressText(r.progress)} · edited {timeAgo(r.updated_at)}
              </span>
            </button>
          ))}
          {rows && rows.length > 0 && (
            <a className="small more-link" href="#/contracts">
              All contracts →
            </a>
          )}
        </section>
      </div>
      <p className="small quiet-link">
        <a href="#/standard-addendum">Standard addendum wording → Edit</a>
      </p>
    </div>
  );
}
