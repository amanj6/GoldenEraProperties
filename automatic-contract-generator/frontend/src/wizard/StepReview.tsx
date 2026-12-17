import { useEffect, useRef, useState } from "react";
import { api, ApiError, saveBlob } from "../api";
import { errorText, useToast } from "../components/ui";
import { formatValue, parseServerTime } from "../format";
import { FIELD, SECTION_STEP, type Blocker, type Review, type ReviewItem, type StepKey } from "../types";
import { useWizard } from "./ctx";

type Kind = "print" | "editable" | "docx";
const SECTIONS = ["parties", "property", "terms", "addendum"] as const;

/** Loads the server's review of the saved draft; reloads whenever the saved version changes. */
export function useReview() {
  const { draft, server, saveState } = useWizard();
  const [rv, setRv] = useState<Review | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api
      .get(`/api/drafts/${draft.id}/review`)
      .then((r) => live && (setRv(r), setErr(null)))
      .catch((e) => live && setErr(errorText(e)));
    return () => {
      live = false;
    };
  }, [draft.id, server.revision]);
  // Only trust the review when it describes exactly what is saved and nothing is waiting to save.
  const current = !!rv && rv.revision === server.revision && saveState === "saved";
  return { rv, err, current, setRv };
}

export function SourceNote({ s }: { s: NonNullable<ReviewItem["source"]> }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="src">
      From {s.label}
      {s.page ? `, page ${s.page}` : ""}
      {s.edited ? " · corrected by you" : ""}
      {s.excerpt && (
        <>
          {" · "}
          <button className="linklike" onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "hide text" : "show text read"}
          </button>
          {open && <div className="mono excerpt">“{s.excerpt}”</div>}
        </>
      )}
    </div>
  );
}

export function ConflictChoice({ b }: { b: Blocker }) {
  const { draft, update, action } = useWizard();
  const toast = useToast();
  const key = b.target;
  async function choose(v: any) {
    const sugg = draft.data.suggestions.find((s) => s.field === key && s.status === "pending" && JSON.stringify(s.value) === JSON.stringify(v));
    try {
      if (sugg) {
        await action((revision, id) => api.post(`/api/drafts/${id}/suggestions/${sugg.id}/accept`, { revision, overwrite: true }));
      } else {
        update((d) => void (d.fields[key] = { ...d.fields[key], v }));
      }
      // Every other unused suggestion for this field is dismissed: the choice is made.
      update((d) => {
        d.suggestions = d.suggestions.map((s) => (s.field === key && s.status === "pending" ? { ...s, status: "rejected" } : s));
      });
      toast({ text: `${FIELD[key]?.label || "Value"} set.` });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }
  return (
    <div className="row" style={{ gap: 6, marginTop: 6 }}>
      {(b.values || []).map((v, i) => (
        <button key={i} className="small" onClick={() => choose(v)}>
          Use “{formatValue(FIELD[key]?.kind || "text", v)}”
        </button>
      ))}
    </div>
  );
}

function Downloads({ rv, final }: { rv: Review; final: boolean }) {
  const { draft, server } = useWizard();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [pages, setPages] = useState<{ rev: number; imgs: string[] } | null>(null);
  const [ready, setReady] = useState<{ rev: number; kind: Kind; url: string; file: File } | null>(null);
  const hasAddendum = rv.addendum_pages > 0;

  // Anything built for an older version is thrown away as soon as the draft changes.
  useEffect(() => {
    if (pages && pages.rev !== server.revision) setPages(null);
    if (ready && ready.rev !== server.revision) {
      URL.revokeObjectURL(ready.url);
      setReady(null);
    }
  }, [server.revision, pages, ready]);

  async function getFile(kind: Kind, incomplete: boolean) {
    const { blob, filename } = await api.download(`/api/drafts/${draft.id}/export/${kind}`, { revision: server.revision, allow_incomplete: incomplete });
    const type = kind === "docx" ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document" : "application/pdf";
    return new File([blob], filename, { type });
  }
  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    try {
      await fn();
    } catch (e) {
      const fit = e instanceof ApiError ? e.detail?.fit : null;
      toast({ text: fit ? fit.map((f: any) => f.message).join(" ") : errorText(e), bad: true });
    } finally {
      setBusy(null);
    }
  }
  const rev = server.revision;
  const preview = () =>
    run("preview", async () => {
      const r = await api.post(`/api/drafts/${draft.id}/preview`, { revision: rev, allow_incomplete: !final });
      setPages({ rev: r.revision, imgs: r.pages });
    });
  const download = (kind: Kind, incomplete = false) =>
    run(kind + (incomplete ? "-draft" : ""), async () => {
      const f = await getFile(kind, incomplete);
      saveBlob(f, f.name);
    });
  const prepare = () =>
    run("prepare", async () => {
      const f = await getFile("print", false);
      if (ready) URL.revokeObjectURL(ready.url);
      setReady({ rev, kind: "print", url: URL.createObjectURL(f), file: f });
    });
  async function share() {
    if (!ready) return;
    const nav = navigator as any;
    if (nav.canShare && nav.canShare({ files: [ready.file] })) {
      try {
        await nav.share({ files: [ready.file], title: ready.file.name });
      } catch (e: any) {
        if (e?.name !== "AbortError") toast({ text: "Sharing didn't work. Download the file instead.", bad: true });
      }
    } else {
      saveBlob(ready.file, ready.file.name);
      toast({ text: "This browser can't share files directly, so the file was downloaded. Attach it in your email app.", info: true });
    }
  }

  return (
    <>
      {final ? (
        <div className="card stack downloads">
          <h2>Download</h2>
          <div className="grid3">
            <div className="stack">
              <button className="primary big" disabled={!!busy} onClick={() => download("print")}>
                {busy === "print" ? "Preparing…" : "⬇ PDF to print"}
              </button>
              <div className="help">The official form with your details, plus the addendum pages.</div>
            </div>
            <div className="stack">
              <button disabled={!!busy} onClick={() => download("editable")}>
                {busy === "editable" ? "Preparing…" : "⬇ Editable PDF"}
              </button>
              <div className="help">Fillable boxes, including blank ones, for a last-minute change in a PDF app.</div>
            </div>
            <div className="stack">
              <button disabled={!!busy || !hasAddendum} onClick={() => download("docx")}>
                {busy === "docx" ? "Preparing…" : "⬇ Word addendum"}
              </button>
              <div className="help">{hasAddendum ? "The addendum as a Word file." : "This contract has no addendum."}</div>
            </div>
          </div>
          <div className="row">
            <button disabled={!!busy} onClick={prepare}>
              {busy === "prepare" ? "Preparing…" : "Print or share from this device"}
            </button>
            {ready && (
              <>
                <a className="btn" href={ready.url} target="_blank" rel="noopener">
                  Open PDF to print
                </a>
                <button className="gold" onClick={share}>
                  Share / Email
                </button>
              </>
            )}
          </div>
          <p className="small muted" style={{ margin: 0 }}>
            Every download is built from this signed-off version (version {rev}). <strong>Changes made inside a downloaded file are not copied back into the app</strong>:
            to change the contract, edit it here and download again.
          </p>
        </div>
      ) : null}
      <div className="card stack">
        <div className="row between">
          <h2 style={{ margin: 0 }}>See the pages</h2>
          <button disabled={!!busy || !rv.ready} onClick={preview} title={rv.ready ? "" : "Fix the items above first"}>
            {busy === "preview" ? "Building…" : pages ? "Refresh pages" : "Show every page"}
          </button>
        </div>
        {!final && (
          <details className="small">
            <summary>Need a draft to discuss before it's finished?</summary>
            <p className="muted">
              You can download an incomplete draft. Every page is marked “INCOMPLETE DRAFT – NOT FOR SIGNING” and missing details stay blank: nothing is made up.
            </p>
            <button className="small" disabled={!!busy} onClick={() => download("print", true)}>
              {busy === "print-draft" ? "Preparing…" : "Download incomplete draft (PDF)"}
            </button>
          </details>
        )}
        {pages && (
          <div className="preview-pages">
            {pages.imgs.map((p, i) => (
              <figure key={i}>
                <img src={`data:image/png;base64,${p}`} alt={`Page ${i + 1}`} loading="lazy" />
                <figcaption>
                  Page {i + 1}
                  {i < 3 ? " · tenancy form" : " · addendum"}
                </figcaption>
              </figure>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

export default function StepReview() {
  const { action, goTarget, goStep, flush, saveState } = useWizard();
  const toast = useToast();
  const { rv, err, current, setRv } = useReview();
  const [checked, setChecked] = useState(false);
  const [signing, setSigning] = useState(false);
  const top = useRef<HTMLDivElement>(null);

  // A new version means a new check: the tick box resets.
  useEffect(() => setChecked(false), [rv?.review_hash]);

  if (err) return <div className="notice bad">{err}</div>;
  if (!rv) return <p className="muted">Preparing the review…</p>;

  const changed = new Set(rv.signoff.changed.map((c) => c.key));
  const fix = (section: string, target: string) => goTarget(SECTION_STEP[section] || section, target);

  async function signOff() {
    setSigning(true);
    try {
      await flush();
      const res = await action((revision, id) => api.post(`/api/drafts/${id}/signoff`, { revision, review_hash: rv!.review_hash }));
      if (res?.review) setRv(res.review);
      toast({ text: "Contract created. You can download it now." });
      top.current?.scrollIntoView({ behavior: "smooth" });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setSigning(false);
    }
  }

  const bySection = (sec: string) => rv.items.filter((i) => i.section === sec);

  return (
    <div className="review" ref={top}>
      {rv.complete && current ? (
        <div className="notice ok big-notice">
          <strong>Contract created.</strong> Signed off {rv.signoff.at ? parseServerTime(rv.signoff.at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : ""}. Download it below.
        </div>
      ) : rv.signoff.at && rv.signoff.changed.length > 0 ? (
        <div className="card changed">
          <h2>Changed since you created it</h2>
          <p className="small muted">Check these changes, then confirm once more at the bottom. Everything else is as you signed it off.</p>
          <ul className="changes">
            {rv.signoff.changed.map((c) => (
              <li key={c.key}>
                <strong>{c.label}</strong>
                <div className="before-after">
                  <span className="before">{c.before || "(blank)"}</span> → <span className="after">{c.after || "(blank)"}</span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {rv.blockers.length > 0 && (
        <div className="card blockers" role="region" aria-label="To fix before creating the contract">
          <h2>Before you can create the contract</h2>
          <ul>
            {rv.blockers.map((b, i) => (
              <li key={i}>
                <span>{b.message}</span>{" "}
                <button className="small" onClick={() => fix(b.section, b.target)}>
                  Fix
                </button>
                {b.kind === "conflict" && <ConflictChoice b={b} />}
              </li>
            ))}
          </ul>
        </div>
      )}

      {SECTIONS.map((sec) => {
        const its = bySection(sec);
        return (
          <section className="card review-section" key={sec}>
            <div className="row between">
              <h2 style={{ margin: 0 }}>{rv.sections[sec]}</h2>
              <button className="small ghost" onClick={() => goStep(SECTION_STEP[sec] as StepKey)}>
                Edit
              </button>
            </div>
            {sec === "addendum" && its.filter((i) => i.key.startsWith("clause:")).length === 0 && <p className="muted small">No additional clauses.</p>}
            <dl className={"review-list" + (sec === "addendum" ? " prose" : "")}>
              {its.map((i) => (
                <div key={i.key} className={"review-row" + (changed.has(i.key) ? " is-changed" : "") + (i.multiline ? " wide" : "")}>
                  <dt>
                    {i.label}
                    {changed.has(i.key) && <span className="badge warn">changed</span>}
                  </dt>
                  <dd>
                    {i.value ? <span className={i.multiline ? "pre" : ""}>{i.value}</span> : <span className="muted">(blank: prints blank)</span>}
                    {i.source && <SourceNote s={i.source} />}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        );
      })}

      {rv.warnings.length > 0 && (
        <div className="card">
          <h3>Worth a look</h3>
          <ul className="small" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.6 }}>
            {rv.warnings.map((w, i) => (
              <li key={i}>{w.message}</li>
            ))}
          </ul>
        </div>
      )}

      {!(rv.complete && current) && (
        <div className="card signoff">
          <h2>Confirm and create</h2>
          <p className="small muted">
            This is an unsigned contract for the parties to check and sign by hand. It isn't an Ejari registration. The addendum wording is a drafting aid, not legal
            advice.
          </p>
          <label className="check big-check">
            <input type="checkbox" checked={checked} disabled={!rv.ready || !current} onChange={(e) => setChecked(e.target.checked)} />
            <span>I've checked everything above, including the additional terms.</span>
          </label>
          {!current && <p className="small muted">{saveState === "error" ? "Save your changes first (see the top of the page)." : "Updating the review…"}</p>}
          {!rv.ready && <p className="small">Fix the items listed at the top first.</p>}
          <button className="primary big" disabled={!rv.ready || !current || !checked || signing} onClick={signOff}>
            {signing ? "Creating…" : "Confirm and create contract"}
          </button>
        </div>
      )}

      <Downloads rv={rv} final={rv.complete && current} />
    </div>
  );
}
