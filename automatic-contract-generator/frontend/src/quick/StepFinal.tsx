import { useEffect, useState } from "react";
import { api, ApiError, saveBlob } from "../api";
import { errorText, useToast } from "../components/ui";
import { parseServerTime } from "../format";
import type { Review } from "../types";
import { useWizard } from "../wizard/ctx";
import { ConflictChoice, SourceNote, useReview } from "../wizard/StepReview";
import { LiteralList, OriginalLine, showOld, useRenewal } from "../renew/NewValues";

type Kind = "print" | "editable" | "docx";

const SECTIONS: [string, string][] = [
  ["parties", "Owner, lessor and tenant"],
  ["property", "Property"],
  ["terms", "Contract"],
  ["addendum", "Addendum"],
];

/** Page images built from the same render as the PDF download. */
function Pages({ rv }: { rv: Review }) {
  const { draft, server } = useWizard();
  const [pages, setPages] = useState<{ rev: number; imgs: string[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!rv.ready || rv.revision !== server.revision) return;
    let live = true;
    setErr(null);
    api
      .post(`/api/drafts/${draft.id}/preview`, { revision: server.revision })
      .then((r) => live && setPages({ rev: r.revision, imgs: r.pages }))
      .catch((e) => live && setErr(errorText(e)));
    return () => {
      live = false;
    };
  }, [draft.id, server.revision, rv.ready, rv.revision]);
  if (!rv.ready) return null;
  if (err) return <div className="notice bad">{err}</div>;
  if (!pages || pages.rev !== server.revision) return <p className="muted">Building the pages…</p>;
  return (
    <div className="preview-pages big-pages">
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
  );
}

function Outputs({ rv }: { rv: Review }) {
  const { draft, server } = useWizard();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [file, setFile] = useState<{ rev: number; file: File; url: string } | null>(null);
  useEffect(() => {
    if (file && file.rev !== server.revision) {
      URL.revokeObjectURL(file.url);
      setFile(null);
    }
  }, [server.revision, file]);

  async function get(kind: Kind) {
    const { blob, filename } = await api.download(`/api/drafts/${draft.id}/export/${kind}`, { revision: server.revision });
    const type = kind === "docx" ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document" : "application/pdf";
    return new File([blob], filename, { type });
  }
  async function pdf() {
    if (file && file.rev === server.revision) return file;
    const f = await get("print");
    const out = { rev: server.revision, file: f, url: URL.createObjectURL(f) };
    setFile(out);
    return out;
  }
  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    try {
      await fn();
    } catch (e) {
      const fit = e instanceof ApiError ? e.detail?.fit : null;
      toast({ text: fit ? fit.map((x: any) => x.message).join(" ") : errorText(e), bad: true });
    } finally {
      setBusy(null);
    }
  }
  const nav = navigator as any;
  const canShareFiles = !!nav.canShare;

  return (
    <section className="card stack downloads">
      <h2>Download, print or share</h2>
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
          {busy === "share" ? "Preparing…" : canShareFiles ? "Share…" : "Download to attach"}
        </button>
      </div>
      {file && <p className="small muted" style={{ margin: 0 }}>The PDF opens in a new tab. Use the browser's print button there.</p>}
      <details>
        <summary className="small">Other formats</summary>
        <div className="row wrap" style={{ marginTop: 8 }}>
          <button className="small" disabled={!!busy} onClick={() => run("docx", async () => { const f = await get("docx"); saveBlob(f, f.name); })}>
            {busy === "docx" ? "Preparing…" : "Word addendum"}
          </button>
          <button className="small" disabled={!!busy} onClick={() => run("editable", async () => { const f = await get("editable"); saveBlob(f, f.name); })}>
            {busy === "editable" ? "Preparing…" : "Editable PDF"}
          </button>
        </div>
        <p className="small muted">Changes made inside a downloaded file are not copied back into the app.</p>
      </details>
      {rv.signoff.at && (
        <p className="small muted" style={{ margin: 0 }}>
          Created {parseServerTime(rv.signoff.at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}. Not signed and not registered with Ejari:
          the parties sign the printed copy.
        </p>
      )}
    </section>
  );
}

/** For a renewal: what changes compared with the original, and wording to check. */
function RenewalChanges() {
  const { draft, goStep } = useWizard();
  const { s } = useRenewal();
  if (!s) return null;
  const changed = s.rows.filter((r) => JSON.stringify(r.old ?? null) !== JSON.stringify(r.new ?? null));
  return (
    <>
      <section className="card">
        <h2>What changes from the original</h2>
        <OriginalLine s={s} />
        {changed.length === 0 ? (
          <p className="small">No dates or amounts changed yet.</p>
        ) : (
          <ul className="changes">
            {changed.map((r) => (
              <li key={r.key}>
                <strong>{r.label}</strong>
                <div className="before-after">
                  <span className="before">{showOld(r)}</span> → <span className="after">{showOld({ kind: r.kind, old: r.new })}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
        <p className="small muted" style={{ marginBottom: 0 }}>
          Everything else is copied from the original, word for word. Signature areas are blank.{" "}
          <button className="linklike" onClick={() => goStep("renewal" as any)}>
            Change the dates and amounts
          </button>
        </p>
      </section>
      <LiteralList items={s.literal} quick={draft.data.flow === "quick"} />
    </>
  );
}

export default function StepFinal() {
  const { action, goTarget, flush, saveState, draft } = useWizard();
  const toast = useToast();
  const { rv, err, current, setRv } = useReview();
  const [checked, setChecked] = useState(false);
  const [signing, setSigning] = useState(false);
  useEffect(() => setChecked(false), [rv?.review_hash]);

  if (err) return <div className="notice bad">{err}</div>;
  if (!rv) return <p className="muted">Preparing the review…</p>;
  const created = rv.complete && current;
  const renewing = !!draft.data.renewal_of;
  const changed = new Set(rv.signoff.changed.map((c) => c.key));

  async function confirm() {
    setSigning(true);
    try {
      await flush();
      const res = await action((revision, id) => api.post(`/api/drafts/${id}/signoff`, { revision, review_hash: rv!.review_hash }));
      if (res?.review) setRv(res.review);
      toast({ text: "Contract created. Download, print or share it below." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setSigning(false);
    }
  }

  return (
    <div className="review">
      {created && (
        <div className="notice ok big-notice">
          <strong>Contract created.</strong> Download, print or share it below.
        </div>
      )}
      {!created && rv.signoff.at && rv.signoff.changed.length > 0 && (
        <div className="notice warn">Changed since it was created: {rv.signoff.changed.map((c) => c.label).join(", ")}. Check and confirm again.</div>
      )}
      {rv.blockers.length > 0 && (
        <section className="card blockers" aria-label="To fix first">
          <h2>To fix first</h2>
          <ul>
            {rv.blockers.map((b, i) => (
              <li key={i}>
                <span>{b.message}</span>{" "}
                <button className="small" onClick={() => goTarget(b.section, b.target)}>
                  Fix
                </button>
                {b.kind === "conflict" && <ConflictChoice b={b} />}
              </li>
            ))}
          </ul>
        </section>
      )}

      {created && <Outputs rv={rv} />}
      {!created && renewing && <RenewalChanges />}

      <section className="card">
        <h2>The contract</h2>
        {!rv.ready && <p className="muted small">The pages appear here once the items above are fixed.</p>}
        <Pages rv={rv} />
      </section>

      <section className="card">
        <h2>Details and where they came from</h2>
        {SECTIONS.map(([sec, title]) => {
          const its = rv.items.filter((i) => i.section === sec && !i.key.startsWith("quick.clause."));
          if (!its.length) return null;
          return (
            <details key={sec} open={its.some((i) => changed.has(i.key))}>
              <summary>
                {title} <span className="small muted">({its.length})</span>
              </summary>
              <dl className="review-list">
                {its.map((i) => (
                  <div key={i.key} className={"review-row" + (changed.has(i.key) ? " is-changed" : "") + (i.multiline ? " wide" : "")}>
                    <dt>
                      {i.label}
                      {changed.has(i.key) && <span className="badge warn">changed</span>}
                    </dt>
                    <dd>
                      {i.value ? <span className={i.multiline ? "pre" : ""}>{i.value}</span> : <span className="muted">(blank: prints blank)</span>}
                      {i.source && <SourceNote s={i.source} />}{" "}
                      <button className="linklike small" onClick={() => goTarget(sec, i.target)}>
                        Change
                      </button>
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
          );
        })}
        {rv.warnings.length > 0 && (
          <>
            <h3>Worth a look</h3>
            <ul className="small" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.6 }}>
              {rv.warnings.map((w, i) => (
                <li key={i}>{w.message}</li>
              ))}
            </ul>
          </>
        )}
      </section>

      {!created && (
        <section className="card signoff">
          <h2>Confirm and create</h2>
          <label className="check big-check">
            <input type="checkbox" checked={checked} disabled={!rv.ready || !current} onChange={(e) => setChecked(e.target.checked)} />
            <span>I've checked the pages and details above.</span>
          </label>
          {!current && <p className="small muted">{saveState === "error" ? "Save your changes first (see the top of the page)." : "Updating…"}</p>}
          <button className="primary big" disabled={!rv.ready || !current || !checked || signing} onClick={confirm}>
            {signing ? "Creating…" : "Create contract"}
          </button>
          <p className="small muted" style={{ marginBottom: 0 }}>
            This makes an unsigned contract for the parties to sign by hand. It isn't an Ejari registration, and the wording isn't legal advice.
          </p>
        </section>
      )}
    </div>
  );
}
