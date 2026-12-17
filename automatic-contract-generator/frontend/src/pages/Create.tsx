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
    <div className="create-page">
      <header className="page-head">
        <h1>Create a contract</h1>
        <p className="muted">Pick how you'd like to make it. Both save as you go, so you can finish on another device.</p>
      </header>
      <div className="start-grid">
        <div className="start-options">
          <button className="opt opt-quick" disabled={!!creating} onClick={() => void start("quick")}>
            <span className="opt-icon" aria-hidden>
              <Icon d="M13 2 4 14h7l-1 8 9-12h-7l1-8z" />
            </span>
            <span className="opt-body">
              <span className="opt-title">
                {creating === "quick" ? "Creating…" : "Quick contract"}
                <span className="opt-badge">Recommended</span>
              </span>
              <span className="opt-sub">3 steps: contract details, addendum, review and download. Uses the standard addendum.</span>
            </span>
            <span className="opt-arrow" aria-hidden>
              →
            </span>
          </button>
          <button className="opt" disabled={!!creating} onClick={() => void start("full")}>
            <span className="opt-icon" aria-hidden>
              <Icon d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0M14 4v4M8 10v4M16 16v4" />
            </span>
            <span className="opt-body">
              <span className="opt-title">{creating === "full" ? "Creating…" : "Flexible contract: more options"}</span>
              <span className="opt-sub">Choose your own terms, utilities, inventory, keys and payment schedule. Saved details and document reading still work.</span>
            </span>
            <span className="opt-arrow" aria-hidden>
              →
            </span>
          </button>
          <button className="opt opt-small" onClick={() => go("/standard-addendum")}>
            <span className="opt-icon" aria-hidden>
              <Icon d="M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4" />
            </span>
            <span className="opt-body">
              <span className="opt-title">Edit the standard addendum wording</span>
              <span className="opt-sub">The clauses every new quick contract starts with.</span>
            </span>
            <span className="opt-arrow" aria-hidden>
              →
            </span>
          </button>
        </div>
        <section className="card drafts-card">
          <div className="row between" style={{ alignItems: "baseline" }}>
            <h2 style={{ margin: 0 }}>Continue a draft</h2>
            {rows && rows.length > 0 && (
              <a className="small more-link" href="#/contracts">
                All contracts →
              </a>
            )}
          </div>
          {rows === null && <p className="muted">Loading…</p>}
          {rows && open.length === 0 && (
            <div className="empty-drafts">
              <p className="muted small" style={{ margin: 0 }}>
                No drafts in progress. A new contract appears here until it's created.
              </p>
            </div>
          )}
          <div className="draft-list">
            {open.map((r) => (
              <button key={r.id} className="draft-item" onClick={() => go(`/draft/${r.id}`)}>
                <span className="draft-dot" aria-hidden />
                <span className="draft-text">
                  <span className="title">{r.title}</span>
                  <span className="small muted">
                    {kindLabel(r)} · {progressText(r.progress)} · edited {timeAgo(r.updated_at)}
                  </span>
                </span>
                <span className="opt-arrow" aria-hidden>
                  →
                </span>
              </button>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}
