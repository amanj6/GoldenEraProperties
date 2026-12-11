import { useEffect, useState } from "react";
import { api } from "../api";
import { go } from "../App";
import { errorText, useConfirm, useToast } from "../components/ui";
import { timeAgo } from "../format";

interface Row {
  id: string;
  title: string;
  updated_at: string;
  complete: boolean;
  open_items: number;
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
      toast({ text: "Copy created. Every detail in it needs confirming again." });
      go(`/draft/${d.id}/parties`);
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
                Edited {timeAgo(r.updated_at)} ·{" "}
                {r.complete ? (
                  <span className="badge ok">Ready to export</span>
                ) : (
                  <span className="badge warn">{r.open_items} item(s) to finish</span>
                )}
              </div>
            </div>
            <button className="primary small" onClick={() => go(`/draft/${r.id}/review`)}>
              Open
            </button>
            <button className="small" onClick={() => duplicate(r.id)} title="Duplicate">
              Duplicate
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
