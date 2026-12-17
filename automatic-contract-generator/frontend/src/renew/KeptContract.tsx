import { useEffect, useMemo, useState } from "react";
import { api, ApiError, saveBlob } from "../api";
import { go } from "../App";
import { errorText, useConfirm, useToast } from "../components/ui";
import { formatAED, formatDate, formatMoneyInput, parseMoney } from "../format";

/** An uploaded old contract (kept exactly as uploaded) or the renewal of one (values changed on a copy). */

export interface KeptRow {
  label: string;
  kind: "date" | "money";
  old: string | number | null;
  old_text: string | null;
  old_typed?: boolean;
  page: number | null;
  new: string | number | null;
  src: string | null;
}
interface Place {
  id: string;
  key: string;
  label: string;
  page: number;
  found: string | null;
  context: string | null;
  where: string | null;
  rect: number[] | null;
  new_text: string | null;
  reason: string | null;
}
interface Summary {
  changed: { key: string; label: string; old: any; new: any; kind: string; places: Place[] }[];
  decide: Place[];
  failed: Place[];
  not_found: { key: string; label: string }[];
  signatures: { page: number; what: string }[];
  kept: { page: number; what: string; why: string }[];
}
interface PageImg {
  name: string;
  width: number;
  height: number;
}
export interface Kept {
  id: string;
  kind: "uploaded" | "renewal";
  title: string;
  revision: number;
  renewal_of: string | null;
  confirmed_at: string | null;
  status?: string;
  pages?: number;
  updated_at: string;
  data: any;
  summary?: Summary;
}

const show = (kind: string, v: any) => (v === null || v === undefined ? "—" : kind === "money" ? formatAED(v) : formatDate(v));
const pagesText = (ps: number[]) => {
  const u = [...new Set(ps)].sort((a, b) => a - b);
  return (u.length === 1 ? "page " : "pages ") + u.join(", ");
};

export async function startKeptRenewal(id: string, toast: ReturnType<typeof useToast>) {
  try {
    const r = await api.post(`/api/contracts/${id}/renew`);
    go(`/kept/${r.id}/values`);
    return true;
  } catch (e) {
    toast({ text: errorText(e), bad: true });
    return false;
  }
}

export default function KeptContractPage({ id, step }: { id: string; step?: string }) {
  const [rec, setRec] = useState<Kept | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setRec(null);
    api
      .get(`/api/contracts/${id}`)
      .then(setRec)
      .catch((e) => setErr(errorText(e)));
  }, [id]);
  if (err) return <div className="notice bad">{err}</div>;
  if (!rec) return <p className="muted">Loading…</p>;
  if (rec.kind === "uploaded") return <Uploaded rec={rec} />;
  return <Renewal rec={rec} setRec={setRec} step={step === "review" || rec.confirmed_at ? "review" : "values"} />;
}

function PageImages({ id, imgs, v, marks, label }: { id: string; imgs: PageImg[]; v: string; marks?: Place[]; label: string }) {
  return (
    <div className="preview-pages big-pages">
      {imgs.map((p, i) => (
        <figure key={p.name} style={{ position: "relative" }}>
          <div style={{ position: "relative" }}>
            <img src={`/api/contracts/${id}/files/${p.name}?v=${v}`} alt={`${label}, page ${i + 1}`} loading="lazy" />
            {(marks || [])
              .filter((m) => m.page === i + 1 && m.rect)
              .map((m) => {
                const k = 110 / 72;
                const [x0, y0, x1, y1] = m.rect as number[];
                return (
                  <span
                    key={m.id}
                    className="change-mark"
                    aria-hidden
                    style={{
                      left: `${((x0 * k - 3) / p.width) * 100}%`,
                      top: `${((y0 * k - 3) / p.height) * 100}%`,
                      width: `${(((x1 - x0) * k + 30) / p.width) * 100}%`,
                      height: `${(((y1 - y0) * k + 6) / p.height) * 100}%`,
                    }}
                  />
                );
              })}
          </div>
          <figcaption>Page {i + 1}</figcaption>
        </figure>
      ))}
    </div>
  );
}

function Uploaded({ rec }: { rec: Kept }) {
  const toast = useToast();
  const confirm = useConfirm();
  const [busy, setBusy] = useState(false);
  const vals = rec.data.values || {};
  const scans: number[] = rec.data.scan_pages || [];
  async function remove() {
    const ok = await confirm({
      title: "Delete this uploaded contract?",
      body: <p>“{rec.title}” and its kept files will be deleted permanently. Renewals made from it keep their own files.</p>,
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.del(`/api/contracts/${rec.id}`);
      go("/contracts");
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }
  return (
    <div className="stack">
      <h1>{rec.title}</h1>
      <p className="muted" style={{ marginTop: 0 }}>
        Uploaded contract · {rec.pages} page{rec.pages === 1 ? "" : "s"} · kept exactly as uploaded
      </p>
      <div className="row wrap">
        <button
          className="primary big"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            if (!(await startKeptRenewal(rec.id, toast))) setBusy(false);
          }}
        >
          {busy ? "Copying…" : "Renew this contract"}
        </button>
        <button
          onClick={async () => {
            const f = rec.data.files?.[0];
            if (!f) return;
            try {
              const { blob } = await api.download(`/api/contracts/${rec.id}/files/${f.name}`, null, "GET");
              saveBlob(blob, f.display_name || f.name);
            } catch (e) {
              toast({ text: errorText(e), bad: true });
            }
          }}
        >
          Download the original
        </button>
        <button className="danger" onClick={remove}>
          Delete
        </button>
      </div>
      <section className="card">
        <h2>Values read from the form</h2>
        {Object.keys(vals).length === 0 ? (
          <p className="muted">
            No values could be read from the tenancy form{scans.length ? " (the pages are scans or photos)" : ""}. When you renew, type the old values and they will be
            searched for.
          </p>
        ) : (
          <dl className="kv">
            {Object.entries(vals).map(([k, v]: [string, any]) => (
              <div key={k}>
                <dt>{k.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())}</dt>
                <dd>
                  {v.text} <span className="muted small">(page {v.page})</span>
                </dd>
              </div>
            ))}
          </dl>
        )}
      </section>
      <PageImages id={rec.id} imgs={rec.data.page_images || []} v={rec.data.source?.sha256 || ""} label="Original" />
    </div>
  );
}

// ---------- renewal ----------

function Renewal({ rec, setRec, step }: { rec: Kept; setRec: (r: Kept) => void; step: "values" | "review" }) {
  const steps = [
    { key: "values", label: "New dates and amounts" },
    { key: "review", label: "Review and download" },
  ];
  const idx = steps.findIndex((s) => s.key === step);
  return (
    <div className="stack">
      <div>
        <h1 style={{ marginBottom: 4 }}>Renew: {rec.data.original_title}</h1>
        <p className="muted" style={{ marginTop: 0 }}>
          A copy of the original with new dates and amounts. The original stays unchanged.{" "}
          <a href={`#/kept/${rec.renewal_of}`} className="quiet-link">
            View the original
          </a>
        </p>
      </div>
      <ol className="rail" aria-label="Steps">
        {steps.map((s, i) => (
          <li key={s.key} className={["rail-step", s.key === step ? "current" : "", i < idx ? "done" : ""].join(" ")}>
            <button
              onClick={() => go(`/kept/${rec.id}/${s.key}`)}
              aria-current={s.key === step ? "step" : undefined}
              disabled={!!rec.confirmed_at && s.key === "values"}
            >
              <span className="rail-dot" aria-hidden>
                {i < idx ? "✓" : i + 1}
              </span>
              <span className="rail-label">{s.label}</span>
            </button>
          </li>
        ))}
      </ol>
      <div className="rail-compact" aria-hidden>
        Step {idx + 1} of {steps.length} · <strong>{steps[idx].label}</strong>
      </div>
      {step === "values" ? <Values rec={rec} setRec={setRec} /> : <Review rec={rec} setRec={setRec} />}
    </div>
  );
}

function DateOrMoney({ kind, value, onChange, label }: { kind: string; value: any; onChange: (v: any) => void; label: string }) {
  const [t, setT] = useState(kind === "money" ? formatMoneyInput(value) : value || "");
  if (kind === "date")
    return <input type="date" aria-label={label} value={t} onChange={(e) => (setT(e.target.value), onChange(e.target.value || null))} />;
  const p = parseMoney(t);
  return (
    <input
      aria-label={label}
      inputMode="decimal"
      placeholder="AED"
      className={p === "invalid" ? "invalid" : ""}
      value={t}
      onChange={(e) => {
        setT(e.target.value);
        const v = parseMoney(e.target.value);
        if (v !== "invalid") onChange(v);
      }}
    />
  );
}

function Values({ rec, setRec }: { rec: Kept; setRec: (r: Kept) => void }) {
  const toast = useToast();
  const rows: Record<string, KeptRow> = rec.data.rows;
  const [edits, setEdits] = useState<Record<string, { new?: any; old?: any }>>({});
  const [busy, setBusy] = useState(false);
  const scans: number[] = rec.data.scan_pages || [];
  const set = (k: string, part: "new" | "old", v: any) => setEdits((e) => ({ ...e, [k]: { ...e[k], [part]: v } }));

  async function save() {
    setBusy(true);
    try {
      const r = await api.put(`/api/contracts/${rec.id}`, { revision: rec.revision, rows: edits });
      setRec(r);
      setEdits({});
      go(`/kept/${rec.id}/review`);
      window.scrollTo({ top: 0 });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card stack">
      {scans.length > 0 && (
        <div className="notice">
          {pagesText(scans).replace(/^p/, "P")} {scans.length === 1 ? "is a scan or photo" : "are scans or photos"}. Values on {scans.length === 1 ? "it" : "them"} are not
          changed here, so check {scans.length === 1 ? "that page" : "those pages"} in the review.
        </div>
      )}
      {Object.entries(rows).map(([k, r]) => {
        const notFound = r.old_text === null || r.old_text === undefined;
        return (
          <div key={k} className="renew-row">
            <div className="grow">
              <div className="title">{r.label}</div>
              <div className="small muted">
                {notFound && !r.old_typed
                  ? "Was: not found in the original."
                  : `Was: ${r.old_text || show(r.kind, r.old)}${r.page ? ` (page ${r.page})` : ""}`}
              </div>
              {notFound && (
                <label className="field small" style={{ marginTop: 6 }}>
                  <span className="lbl">Old value, if it is in the contract (it will be searched for)</span>
                  <DateOrMoney kind={r.kind} value={r.old} label={`Old ${r.label}`} onChange={(v) => set(k, "old", v)} />
                </label>
              )}
            </div>
            <label className="field">
              <span className="lbl">
                New {r.src ? <span className="muted small">· {r.src}</span> : null}
              </span>
              <DateOrMoney kind={r.kind} value={r.new} label={`New ${r.label}`} onChange={(v) => set(k, "new", v)} />
            </label>
          </div>
        );
      })}
      <p className="small muted">
        Only these values are changed, wherever they are found. Wording, clause order and layout stay as in the original. Amounts written in words are not searched
        for.
      </p>
      <div className="row">
        <button className="primary big" disabled={busy} onClick={save}>
          {busy ? "Making the renewed copy…" : "Save and continue"}
        </button>
      </div>
    </section>
  );
}

function Review({ rec, setRec }: { rec: Kept; setRec: (r: Kept) => void }) {
  const toast = useToast();
  const s = rec.summary as Summary;
  const [decisions, setDecisions] = useState<Record<string, string>>(rec.data.decisions || {});
  const [busy, setBusy] = useState<string | null>(null);
  const [marks, setMarks] = useState(true);
  const [compare, setCompare] = useState(false);
  const [looked, setLooked] = useState(false);
  const [original, setOriginal] = useState<Kept | null>(null);
  const prev = rec.data.preview || {};
  const dirty = JSON.stringify(decisions) !== JSON.stringify(rec.data.decisions || {});
  const allPlaces = useMemo(() => s.changed.flatMap((g) => g.places), [s]);
  const sigPages = s.signatures.map((x) => x.page);

  useEffect(() => {
    if (compare && !original && rec.renewal_of) api.get(`/api/contracts/${rec.renewal_of}`).then(setOriginal).catch(() => setCompare(false));
  }, [compare, original, rec.renewal_of]);

  async function applyDecisions() {
    setBusy("apply");
    try {
      setRec(await api.put(`/api/contracts/${rec.id}`, { revision: rec.revision, decisions }));
      setLooked(false);
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setBusy(null);
    }
  }
  async function confirmIt() {
    setBusy("confirm");
    try {
      setRec(await api.post(`/api/contracts/${rec.id}/confirm`, { revision: rec.revision, sha256: prev.sha256 }));
      toast({ text: "Renewal created." });
    } catch (e) {
      toast({ text: e instanceof ApiError && e.status === 409 ? errorText(e) : errorText(e), bad: true });
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <section className="card stack">
        <h2>What changed</h2>
        {s.changed.length === 0 && <p className="muted">Nothing was changed yet.</p>}
        {s.changed.length > 0 && (
          <ul className="changes">
            {s.changed.map((g) => (
              <li key={g.key}>
                <strong>{g.label}</strong> {show(g.kind, g.old)} → {show(g.kind, g.new)}{" "}
                <span className="muted small">· {pagesText(g.places.map((p) => p.page))}</span>
              </li>
            ))}
          </ul>
        )}
        {s.decide.length > 0 && (
          <div className="stack">
            <h3>Needs your decision</h3>
            <p className="small muted" style={{ marginTop: 0 }}>
              The same figure appears here, but not next to wording that says what it is. It stays as it is unless you tick it.
            </p>
            {s.decide.map((p) => (
              <label key={p.id} className="check-row">
                <input
                  type="checkbox"
                  checked={decisions[p.id] === "change"}
                  onChange={(e) => setDecisions((d) => ({ ...d, [p.id]: e.target.checked ? "change" : "keep" }))}
                />
                <span>
                  Change to the new {p.label.toLowerCase()} · page {p.page}
                  <br />
                  <span className="small muted">“…{p.context}…”</span>
                </span>
              </label>
            ))}
          </div>
        )}
        {dirty && (
          <div className="row">
            <button className="primary" disabled={!!busy} onClick={applyDecisions}>
              {busy === "apply" ? "Remaking the copy…" : "Apply and remake the copy"}
            </button>
          </div>
        )}
        {(s.failed.length > 0 || s.not_found.length > 0) && (
          <div className="stack">
            <h3>Couldn't change</h3>
            <ul className="changes">
              {s.failed.map((p) => (
                <li key={p.id}>
                  <strong>{p.label}</strong> on page {p.page} (“{p.found}”): {p.reason} Change it by hand on the printed copy, or upload a clearer file.
                </li>
              ))}
              {s.not_found.map((n) => (
                <li key={n.key}>
                  <strong>{n.label}</strong>: the old value wasn't found anywhere in the contract.{" "}
                  <a href={`#/kept/${rec.id}/values`}>Check the old value</a>
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="small">
          {s.signatures.length > 0
            ? `Signatures removed: ${s.signatures.length} item${s.signatures.length === 1 ? "" : "s"} (signatures, stamps and signature dates) on ${pagesText(sigPages)}.`
            : "No signatures or stamps were found in the signature areas."}
          {s.kept.length > 0 && ` ${s.kept.length} picture${s.kept.length === 1 ? "" : "s"} only partly inside a signature area (for example a logo) ${s.kept.length === 1 ? "was" : "were"} kept: check the preview.`}
        </p>
        {(rec.data.scan_pages || []).length > 0 && (
          <div className="notice">
            {pagesText(rec.data.scan_pages).replace(/^p/, "P")}: scans or photos, not changed here. Look at them in the preview.
          </div>
        )}
      </section>

      <section className="stack">
        <div className="row wrap" style={{ alignItems: "center" }}>
          <h2 style={{ margin: 0 }} className="grow">
            The renewed contract
          </h2>
          <label className="check-row small">
            <input type="checkbox" checked={marks} onChange={(e) => setMarks(e.target.checked)} /> Show changes
          </label>
          <label className="check-row small">
            <input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} /> Compare with the original
          </label>
        </div>
        <p className="small muted" style={{ marginTop: 0 }}>
          These pictures are drawn from the exact file you download. The outlines are only shown here, never in the PDF.
        </p>
        <div className={compare ? "compare" : ""}>
          <PageImages id={rec.id} imgs={prev.page_images || []} v={prev.sha256 || ""} marks={marks ? allPlaces : []} label="Renewed contract" />
          {compare && original && (
            <PageImages
              id={original.id}
              imgs={(original.kind === "uploaded" ? original.data.page_images : original.data.preview?.page_images) || []}
              v={original.data.source?.sha256 || original.data.preview?.sha256 || ""}
              label="Original"
            />
          )}
        </div>
      </section>

      {rec.confirmed_at ? (
        <KeptOutputs rec={rec} />
      ) : (
        <section className="card stack">
          <label className="check-row">
            <input type="checkbox" checked={looked} disabled={dirty} onChange={(e) => setLooked(e.target.checked)} />
            <span>I've looked at every page of the renewed contract above.</span>
          </label>
          <div className="row">
            <button className="primary big" disabled={!looked || dirty || !!busy} onClick={confirmIt}>
              {busy === "confirm" ? "Creating…" : "Create renewal"}
            </button>
          </div>
        </section>
      )}
    </>
  );
}

function KeptOutputs({ rec }: { rec: Kept }) {
  const toast = useToast();
  const [file, setFile] = useState<{ file: File; url: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => () => void (file && URL.revokeObjectURL(file.url)), [file]);
  async function pdf() {
    if (file) return file;
    const { blob, filename } = await api.download(`/api/contracts/${rec.id}/files/contract.pdf`, null, "GET");
    const f = new File([blob], filename, { type: "application/pdf" });
    const out = { file: f, url: URL.createObjectURL(f) };
    setFile(out);
    return out;
  }
  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    try {
      await fn();
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setBusy(null);
    }
  }
  const nav = navigator as any;
  return (
    <section className="card stack downloads">
      <h2>Download, print or share</h2>
      <p className="small muted" style={{ marginTop: 0 }}>
        Created {formatDate(rec.confirmed_at!.slice(0, 10))}. Not signed and not registered: print it for signatures.
      </p>
      <div className="row wrap">
        <button className="primary big" disabled={!!busy} onClick={() => run("dl", async () => { const x = await pdf(); saveBlob(x.file, x.file.name); })}>
          {busy === "dl" ? "Preparing…" : "Download PDF"}
        </button>
        {file ? (
          <a className="btn big" href={file.url} target="_blank" rel="noopener">
            Open the PDF to print
          </a>
        ) : (
          <button className="big" disabled={!!busy} onClick={() => run("print", async () => void (await pdf()))}>
            {busy === "print" ? "Preparing…" : "Print…"}
          </button>
        )}
        <button
          className="big"
          disabled={!!busy}
          onClick={() =>
            run("share", async () => {
              const f = (await pdf()).file;
              if (nav.canShare && nav.canShare({ files: [f] })) {
                try {
                  await nav.share({ files: [f], title: f.name });
                } catch (e: any) {
                  if (e?.name !== "AbortError") throw new Error("Sharing didn't work. Download the PDF, then attach it.");
                }
              } else {
                saveBlob(f, f.name);
                toast({ text: "This browser can't share files directly, so the PDF was downloaded. Attach it in your email app.", info: true });
              }
            })
          }
        >
          {busy === "share" ? "Preparing…" : nav.canShare ? "Share…" : "Download to attach"}
        </button>
      </div>
    </section>
  );
}
