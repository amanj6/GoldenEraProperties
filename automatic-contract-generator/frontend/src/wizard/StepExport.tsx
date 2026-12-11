import { useState } from "react";
import { api, ApiError, saveBlob } from "../api";
import { errorText, useToast } from "../components/ui";
import { useWizard } from "./ctx";
import { useCheck } from "./StepReview";

type Kind = "print" | "editable" | "docx";

export default function StepExport() {
  const { draft, goStep } = useWizard();
  const toast = useToast();
  const check = useCheck();
  const [allowIncomplete, setAllowIncomplete] = useState(false);
  const [pages, setPages] = useState<string[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [ready, setReady] = useState<{ kind: Kind; url: string; file: File } | null>(null);

  const final = !!check?.can_export_final;
  const fitProblems = check?.fit || [];
  const canGo = fitProblems.length === 0 && (final || allowIncomplete);
  const hasAddendum = draft.data.clauses.some((c) => c.included) || draft.data.inventory.include || draft.data.payment.schedule_in_addendum;

  async function getFile(kind: Kind) {
    const { blob, filename } = await api.download(`/api/drafts/${draft.id}/export/${kind}`, { allow_incomplete: !final && allowIncomplete });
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

  const preview = () =>
    run("preview", async () => {
      const r = await api.post(`/api/drafts/${draft.id}/preview`, { allow_incomplete: !final && allowIncomplete });
      setPages(r.pages);
    });

  const download = (kind: Kind) =>
    run(kind, async () => {
      const f = await getFile(kind);
      saveBlob(f, f.name);
    });

  const prepare = (kind: Kind) =>
    run("prepare-" + kind, async () => {
      const f = await getFile(kind);
      if (ready) URL.revokeObjectURL(ready.url);
      setReady({ kind, url: URL.createObjectURL(f), file: f });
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
      toast({ text: "This browser can't share files directly. The file was downloaded: attach it in your email app." });
    }
  }

  return (
    <div>
      {check === null && <p className="muted">Checking the draft…</p>}
      {check && !final && (
        <div className="card">
          <h2>Not ready for a final export</h2>
          <ul className="small" style={{ paddingLeft: 18, lineHeight: 1.6 }}>
            {check.missing.map((m) => (
              <li key={"m" + m.field}>Missing: {m.label}</li>
            ))}
            {check.invalid.map((m) => (
              <li key={"i" + m.field}>
                {m.label}: {m.message}
              </li>
            ))}
            {check.unconfirmed.length > 0 && <li>{check.unconfirmed.length} value(s) not confirmed yet</li>}
            {check.clauses.map((c) => (
              <li key={"c" + c.clause}>
                Addendum, {c.title}: {c.message}
              </li>
            ))}
            {check.sections_unreviewed.length > 0 && <li>Sections not reviewed: {check.sections_unreviewed.join(", ")}</li>}
            {fitProblems.map((f) => (
              <li key={"f" + f.field} className="err">
                {f.message}
              </li>
            ))}
          </ul>
          <button className="primary" onClick={() => goStep("review")}>
            Go to Review
          </button>
          {fitProblems.length === 0 && (
            <label className="check" style={{ marginTop: 12 }}>
              <input type="checkbox" checked={allowIncomplete} onChange={(e) => setAllowIncomplete(e.target.checked)} />
              <span>
                Make an <strong>incomplete draft</strong> anyway. Every page is marked “INCOMPLETE DRAFT – NOT FOR SIGNING”. Missing details stay blank: nothing is
                made up.
              </span>
            </label>
          )}
        </div>
      )}
      {check && final && <div className="notice ok">All details and clauses are confirmed. Check the preview before anyone signs.</div>}

      <div className="card stack">
        <h2>Preview and download</h2>
        <div className="row">
          <button className="primary" disabled={!canGo || !!busy} onClick={preview}>
            {busy === "preview" ? "Building preview…" : "Show preview of every page"}
          </button>
        </div>
        <div className="grid3">
          <div className="stack">
            <button disabled={!canGo || !!busy} onClick={() => download("print")}>
              {busy === "print" ? "Preparing…" : "⬇ Download PDF for printing"}
            </button>
            <div className="help">The original form with your details, plus the addendum.</div>
          </div>
          <div className="stack">
            <button disabled={!canGo || !!busy} onClick={() => download("editable")}>
              {busy === "editable" ? "Preparing…" : "⬇ Download editable PDF"}
            </button>
            <div className="help">Fillable fields for the form and for each clause, for small last-minute changes in a PDF app.</div>
          </div>
          <div className="stack">
            <button disabled={!canGo || !!busy || !hasAddendum} onClick={() => download("docx")}>
              {busy === "docx" ? "Preparing…" : "⬇ Download Word addendum"}
            </button>
            <div className="help">{hasAddendum ? "The addendum as an editable Word file. Use it with the editable PDF form." : "No addendum in this draft."}</div>
          </div>
        </div>
        <hr />
        <h3>Print or share from this device</h3>
        <div className="row">
          <button disabled={!canGo || !!busy} onClick={() => prepare("print")}>
            {busy === "prepare-print" ? "Preparing…" : "Prepare PDF to print / share"}
          </button>
          {ready && (
            <>
              <a className="btn primary" href={ready.url} target="_blank" rel="noopener">
                Open PDF (then Print)
              </a>
              <button className="gold" onClick={share}>
                Share / Email
              </button>
            </>
          )}
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          On iPhone, “Share / Email” opens the share sheet with the PDF attached; pick Mail. Elsewhere, if direct sharing isn't supported the PDF downloads so you can attach it
          in your email app. Nothing is sent until you send it yourself.
        </p>
        <div className="notice info small">
          <strong>Changes:</strong> to change anything, use <button className="small ghost" onClick={() => goStep("parties")}>Edit in app</button> and download again; both
          PDFs are rebuilt from the saved draft and a clean blank form. Edits made inside a downloaded PDF or Word file are not copied back into the app.
        </div>
        <ul className="small muted" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.6 }}>
          <li>Signature and signature-date spaces are left blank on every page for the parties to sign by hand.</li>
          <li>This is an unsigned draft. It is not an Ejari registration or certificate, and does not register anything with the Dubai Land Department.</li>
          <li>File names contain only the building, unit and start date: no names or ID numbers.</li>
        </ul>
      </div>

      {pages && (
        <div className="card">
          <h2>Preview ({pages.length} pages)</h2>
          <div className="preview-pages">
            {pages.map((p, i) => (
              <figure key={i}>
                <img src={`data:image/png;base64,${p}`} alt={`Page ${i + 1}`} loading="lazy" />
                <figcaption>
                  Page {i + 1}
                  {i < 3 ? " · tenancy form" : " · addendum"}
                </figcaption>
              </figure>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
