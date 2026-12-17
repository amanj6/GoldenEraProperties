import { useEffect, useState } from "react";
import { api } from "../api";
import { go } from "../App";
import { errorText, useConfirm, useToast } from "../components/ui";
import { formatDate, timeAgo } from "../format";
import type { Progress } from "../types";

interface Row {
  id: string;
  title: string;
  updated_at: string;
  progress: Progress;
}

function StatusBadge({ p }: { p: Progress }) {
  if (p.state === "created") return <span className="badge ok">Created {p.signed_at ? formatDate(p.signed_at.slice(0, 10)) : ""}</span>;
  if (p.state === "changed") return <span className="badge warn">Changed since created</span>;
  if (p.state === "ready") return <span className="badge info">Ready to review</span>;
  return <span className="badge">{p.open_items ? `Needs ${p.open_items} detail${p.open_items === 1 ? "" : "s"}` : "In progress"}</span>;
}

export default function DraftsPage() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  const confirm = useConfirm();

  const load = () => api.get("/api/drafts").then(setRows).catch((e) => setErr(errorText(e)));
  useEffect(() => {
    load();
  }, []);

  async function duplicate(id: string) {
    try {
      const d = await api.post(`/api/drafts/${id}/duplicate`);
      toast({ text: "Renewal copy created. Update the dates and rent, then review and create it.", info: true });
      go(`/draft/${d.id}/terms`);
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  async function remove(r: Row) {
    const ok = await confirm({
      title: "Delete this draft?",
      body: <p>“{r.title}” will be deleted permanently. Saved people and properties are not affected.</p>,
      confirmLabel: "Delete draft",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.del(`/api/drafts/${r.id}`);
      toast({ text: "Draft deleted." });
      load();
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  return (
    <div>
      <div className="row between">
        <div>
          <h1>Saved drafts</h1>
          <p className="muted small" style={{ marginTop: 0 }}>
            Drafts are saved to your account, so they open on the laptop and the iPhone.
          </p>
        </div>
        <button className="primary" onClick={() => go("/new")}>
          ＋ New tenancy
        </button>
      </div>
      {err && <div className="notice bad">{err}</div>}
      <div className="card">
        {rows === null && <p className="muted">Loading…</p>}
        {rows?.length === 0 && <p className="muted">No drafts yet. Start one with “New tenancy”.</p>}
        {rows?.map((r) => (
          <div key={r.id} className="list-item">
            <div className="grow">
              <div className="title">{r.title}</div>
              <div className="small muted">
                <StatusBadge p={r.progress} /> · edited {timeAgo(r.updated_at)}
              </div>
            </div>
            <button className="primary small" onClick={() => go(`/draft/${r.id}/${r.progress.state === "in_progress" ? "parties" : "review"}`)}>
              {r.progress.state === "created" ? "Open" : "Continue"}
            </button>
            <button className="small" onClick={() => duplicate(r.id)} aria-label={`Renew ${r.title}`}>
              Renew
            </button>
            <button className="small danger" onClick={() => remove(r)} aria-label={`Delete ${r.title}`}>
              Delete
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
