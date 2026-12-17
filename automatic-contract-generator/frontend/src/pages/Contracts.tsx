import { useEffect, useState } from "react";
import { api } from "../api";
import { go } from "../App";
import { errorText, useConfirm, useToast } from "../components/ui";
import { formatDate, timeAgo } from "../format";
import type { Progress } from "../types";
import { startKeptRenewal, type Kept } from "../renew/KeptContract";
import { startRenewal, useKept } from "./Renew";

export interface ContractRow {
  id: string;
  title: string;
  updated_at: string;
  progress: Progress;
  flow: "quick" | "full";
  renewal_of: string | null;
  kept_pdf: boolean;
}

export function kindLabel(r: ContractRow): string {
  const kind = r.flow === "quick" ? "Quick contract" : "Flexible contract";
  return r.renewal_of ? `${kind} · renewal` : kind;
}

export function progressText(p: Progress) {
  if (p.state === "created") return `Created ${p.signed_at ? formatDate(p.signed_at.slice(0, 10)) : ""}`;
  if (p.state === "changed") return `Changed since it was created (${p.changed})`;
  if (p.state === "ready") return "Ready to review";
  return p.open_items ? `Needs ${p.open_items} detail${p.open_items === 1 ? "" : "s"}` : "In progress";
}

export function useContracts() {
  const [rows, setRows] = useState<ContractRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () =>
    api
      .get("/api/drafts")
      .then((r) => (setRows(r), setErr(null)))
      .catch((e) => (setErr(errorText(e)), setRows([])));
  useEffect(() => {
    load();
  }, []);
  return { rows, err, load };
}

export const isCreated = (r: ContractRow) => r.progress.state === "created";

export default function ContractsPage() {
  const { rows, err, load } = useContracts();
  const { kept, loadKept } = useKept();
  const [tab, setTab] = useState<"drafts" | "completed">("drafts");
  const toast = useToast();
  const confirm = useConfirm();

  async function remove(r: ContractRow) {
    const ok = await confirm({
      title: isCreated(r) ? "Delete this contract?" : "Delete this draft?",
      body: (
        <p>
          “{r.title}” will be deleted permanently{r.kept_pdf ? ", including the PDF kept when it was created" : ""}. Saved people, saved properties and
          any renewals made from it are not affected.
        </p>
      ),
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.del(`/api/drafts/${r.id}`);
      toast({ text: "Deleted." });
      load();
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  const keptDone = (k: Kept) => k.kind === "uploaded" || !!k.confirmed_at;
  const shown = (rows || []).filter((r) => (tab === "completed" ? isCreated(r) : !isCreated(r)));
  const shownKept = (kept || []).filter((k) => (tab === "completed" ? keptDone(k) : !keptDone(k)));
  const count = (t: "drafts" | "completed") =>
    (rows || []).filter((r) => (t === "completed" ? isCreated(r) : !isCreated(r))).length +
    (kept || []).filter((k) => (t === "completed" ? keptDone(k) : !keptDone(k))).length;

  async function removeKept(k: Kept) {
    const ok = await confirm({
      title: k.kind === "uploaded" ? "Delete this uploaded contract?" : "Delete this renewal?",
      body: (
        <p>
          “{k.title}” and its kept files will be deleted permanently.{" "}
          {k.kind === "uploaded" ? "Renewals made from it keep their own files." : "The original it was made from is not affected."}
        </p>
      ),
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.del(`/api/contracts/${k.id}`);
      toast({ text: "Deleted." });
      loadKept();
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  return (
    <div>
      <h1>Contracts</h1>
      <div className="seg tabs" role="tablist" aria-label="Contracts">
        {(["drafts", "completed"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>
            {t === "drafts" ? "Drafts" : "Completed"} ({count(t)})
          </button>
        ))}
      </div>
      {err && <div className="notice bad">{err}</div>}
      <div className="card">
        {rows === null && <p className="muted">Loading…</p>}
        {rows && kept && shown.length + shownKept.length === 0 && (
          <p className="muted">{tab === "drafts" ? "No drafts in progress." : "No completed contracts yet. They appear here once created."}</p>
        )}
        {shownKept.map((k) => (
          <div key={k.id} className="list-item wrap-sm">
            <div className="grow" style={{ minWidth: 0 }}>
              <div className="title">{k.title}</div>
              <div className="small muted">
                {k.kind === "uploaded" ? "Uploaded contract" : k.confirmed_at ? `Renewal · created ${formatDate(k.confirmed_at.slice(0, 10))}` : "Renewal · not created yet"} · edited{" "}
                {timeAgo(k.updated_at)}
              </div>
            </div>
            <div className="row" style={{ gap: 6 }}>
              <button className="primary small" onClick={() => go(`/kept/${k.id}`)}>
                {keptDone(k) ? "Open" : "Continue"}
              </button>
              {keptDone(k) && (
                <button className="small" onClick={() => void startKeptRenewal(k.id, toast)} aria-label={`Renew ${k.title}`}>
                  Renew
                </button>
              )}
              <button className="small danger" onClick={() => removeKept(k)} aria-label={`Delete ${k.title}`}>
                Delete
              </button>
            </div>
          </div>
        ))}
        {shown.map((r) => (
          <div key={r.id} className="list-item wrap-sm">
            <div className="grow" style={{ minWidth: 0 }}>
              <div className="title">{r.title}</div>
              <div className="small muted">
                {kindLabel(r)} · {progressText(r.progress)} · edited {timeAgo(r.updated_at)}
              </div>
            </div>
            <div className="row" style={{ gap: 6 }}>
              <button className="primary small" onClick={() => go(`/draft/${r.id}${isCreated(r) ? "/review" : ""}`)}>
                {isCreated(r) ? "Open" : "Continue"}
              </button>
              {isCreated(r) && (
                <button className="small" onClick={() => void startRenewal(r.id, toast)} aria-label={`Renew ${r.title}`}>
                  Renew
                </button>
              )}
              <button className="small danger" onClick={() => remove(r)} aria-label={`Delete ${r.title}`}>
                Delete
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
