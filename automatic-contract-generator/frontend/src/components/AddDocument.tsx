import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { useWizard } from "../wizard/ctx";
import ScanEditor, { type HeldImage, type ScanEdit } from "./ScanEditor";
import { errorText, useToast } from "./ui";

export const DOC_TYPES = [
  { value: "emirates_id", label: "Emirates ID", party: true },
  { value: "passport", label: "Passport or ID card (other country)", party: true },
  { value: "trade_licence", label: "Trade licence", party: true },
  { value: "title_deed", label: "Title deed", party: false },
  { value: "ejari", label: "Ejari certificate", party: false },
  { value: "tenancy_contract", label: "Earlier tenancy contract", party: false },
  { value: "other", label: "Other (show text only)", party: false },
];

export const HEIC_HELP =
  "This is an iPhone HEIC photo, which this browser can't convert. On the iPhone, take the photo or pick it from Photos in this app " +
  "(it's converted automatically), or set Settings › Camera › Formats › Most Compatible. On Windows, open it in Photos and use " +
  "Save as / Export as JPEG, then choose the JPEG.";

const isHeic = (f: File) => /image\/hei[cf]/i.test(f.type) || /\.hei[cf]$/i.test(f.name);

/** iPhone HEIC photos: convert to JPEG in the browser when it can decode them (Safari can).
 * Returns null when this browser can't, so the user gets clear instructions instead. */
export async function heicToJpeg(f: File): Promise<File | null> {
  try {
    const bmp = await createImageBitmap(f);
    const c = document.createElement("canvas");
    c.width = bmp.width;
    c.height = bmp.height;
    c.getContext("2d")!.drawImage(bmp, 0, 0);
    bmp.close?.();
    const blob: Blob | null = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.92));
    if (!blob) return null;
    return new File([blob], f.name.replace(/\.hei[cf]$/i, "") + ".jpg", { type: "image/jpeg" });
  } catch {
    return null;
  }
}

interface ReadResult {
  id: string;
  name: string;
  status: string;
  message?: string;
  pages?: number;
  methods?: string[];
  found?: number;
  note?: string;
  language?: string;
  engine?: string;
  engine_note?: string;
  arabic?: string[];
  text?: { page: number; method: string; lines: { text: string; conf: number }[] }[];
}

interface Held {
  hold_id: string;
  name: string;
  kind: "pdf" | "image";
  docType: string;
  role: string;
  image?: HeldImage;
  lastEdit?: ScanEdit | null;
  result?: ReadResult;
}

const langKey = (id: string) => `gep-ocr-lang-${id}`;
const LANGS = [
  { v: "en", t: "English" },
  { v: "ar_en", t: "Arabic and English" },
];

export default function AddDocument({ onDone }: { onDone?: () => void }) {
  const { draft, action, status } = useWizard();
  const toast = useToast();
  const [docType, setDocType] = useState("emirates_id");
  const [role, setRole] = useState("");
  const [lang, setLang] = useState<string>(() => localStorage.getItem(langKey(draft.id)) || "en");
  const [phase, setPhase] = useState<"" | "uploading" | "reading">("");
  const [progress, setProgress] = useState(0);
  const [queue, setQueue] = useState<File[]>([]);
  const [editing, setEditing] = useState<Held | null>(null);
  const [done, setDone] = useState<Held[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const cam = useRef<HTMLInputElement>(null);
  const pick = useRef<HTMLInputElement>(null);
  const held = useRef<Set<string>>(new Set());
  const party = DOC_TYPES.find((d) => d.value === docType)!.party;
  const ready = !party || role !== "";
  const canRead = status.ocr_available;

  useEffect(() => localStorage.setItem(langKey(draft.id), lang), [draft.id, lang]);
  // Leaving this screen: the held originals are deleted now rather than after 30 minutes.
  useEffect(() => {
    const ids = held.current;
    return () => {
      for (const h of ids) void api.del(`/api/drafts/${draft.id}/scans/${h}`).catch(() => {});
    };
  }, [draft.id]);

  // Files are handled one at a time; photos open the editor.
  useEffect(() => {
    if (!editing && !phase && queue.length) {
      const [f, ...rest] = queue;
      setQueue(rest);
      void addFile(f);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queue, editing, phase]);

  async function addFile(file: File) {
    setErr(null);
    let f = file;
    if (isHeic(file)) {
      const j = await heicToJpeg(file);
      if (!j) {
        setErr(`${file.name}: ${HEIC_HELP}`);
        return;
      }
      f = j;
    }
    const form = new FormData();
    form.append("file", f, f.name);
    setPhase("uploading");
    setProgress(0);
    try {
      const r = await api.upload(`/api/drafts/${draft.id}/scans`, form, setProgress);
      held.current.add(r.hold_id);
      const h: Held = { hold_id: r.hold_id, name: r.name, kind: r.kind, docType, role: party ? role : "" };
      if (r.kind === "image") {
        setEditing({ ...h, image: r as HeldImage });
        setPhase("");
      } else {
        setPhase("");
        await read(h, null);
      }
    } catch (e) {
      setPhase("");
      setErr(`${file.name}: ${e instanceof ApiError ? errorText(e) : "The upload failed. Check the connection and try again."}`);
    }
  }

  async function read(h: Held, edit: ScanEdit | null, language = lang, retryOf?: string) {
    setPhase("reading");
    setErr(null);
    try {
      const res = await action((_rev, id) =>
        api.post(`/api/drafts/${id}/scans/${h.hold_id}/read`, {
          doc_type: h.docType,
          role: h.role,
          language,
          edit,
          retry_of: retryOf || null,
        })
      );
      const r: ReadResult = res.result;
      const item = { ...h, lastEdit: edit, result: r };
      setEditing(null);
      setDone((xs) => [item, ...xs.filter((x) => x.hold_id !== h.hold_id)]);
      if (r.status === "done")
        toast({ text: r.found ? `Read ${r.name}: ${r.found} value(s) found.` : `Read ${r.name}: nothing matched. Type the details instead.` });
      else toast({ text: `${r.name}: ${r.message}`, bad: true });
    } catch (e) {
      setErr(`${h.name}: ${errorText(e)} Your draft is unchanged.`);
    } finally {
      setPhase("");
    }
  }

  function finish(h: Held) {
    held.current.delete(h.hold_id);
    void api.del(`/api/drafts/${draft.id}/scans/${h.hold_id}`).catch(() => {});
    setDone((xs) => xs.filter((x) => x.hold_id !== h.hold_id));
  }

  // Copy the chosen files before clearing the input (clearing empties its file list).
  const takeFiles = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (files.length) setQueue((q) => [...q, ...files]);
  };

  const busy = !!phase;
  const otherLang = lang === "en" ? "ar_en" : "en";
  return (
    <div className="stack">
      {!canRead && <div className="notice warn">Text recognition isn't installed on this computer. Type the details instead.</div>}
      {!editing && (
        <>
          <div className="grid2">
            <label className="field">
              <span className="lbl">What is it?</span>
              <select value={docType} onChange={(e) => setDocType(e.target.value)}>
                {DOC_TYPES.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </select>
            </label>
            {party && (
              <label className="field">
                <span className="lbl">Whose document?</span>
                <select value={role} onChange={(e) => setRole(e.target.value)}>
                  <option value="">Choose…</option>
                  <option value="owner">Owner</option>
                  <option value="lessor">Lessor</option>
                  <option value="tenant">Tenant</option>
                </select>
                <div className="help">{role ? "Details only go to this person's fields." : "Choose this first, so details go to the right person."}</div>
              </label>
            )}
          </div>
          <fieldset className="field">
            <legend className="lbl">Language on the document</legend>
            <div className="seg" role="radiogroup" aria-label="Language on the document">
              {LANGS.map((l) => (
                <button key={l.v} role="radio" aria-checked={lang === l.v} className={lang === l.v ? "on" : ""} onClick={() => setLang(l.v)}>
                  {l.t}
                </button>
              ))}
            </div>
            <div className="help">
              {lang === "en"
                ? "Reads English text only."
                : "Also reads Arabic, shown for reference only. Arabic is never translated and isn't put into the contract, which prints English only."}
            </div>
          </fieldset>
          <div className="row wrap">
            <button className="primary" disabled={!ready || busy || !canRead} onClick={() => cam.current?.click()}>
              📷 Take photo
            </button>
            <button disabled={!ready || busy || !canRead} onClick={() => pick.current?.click()}>
              Choose files
            </button>
          </div>
          <p className="small muted" style={{ margin: 0 }}>
            PDF, JPEG or PNG, up to 15 MB and 8 pages. Read on this computer only, never sent to an outside service. Photos can be straightened
            before reading.
          </p>
        </>
      )}
      <input ref={cam} type="file" accept="image/*" capture="environment" hidden onChange={takeFiles} />
      <input
        ref={pick}
        type="file"
        accept="application/pdf,image/jpeg,image/png,image/heic,image/heif,.pdf,.jpg,.jpeg,.png,.heic,.heif"
        multiple
        hidden
        onChange={takeFiles}
      />

      {phase && (
        <div aria-live="polite">
          <div className="small">{phase === "uploading" ? `Uploading… ${progress}%` : "Reading the text… this can take up to a minute."}</div>
          <div className="progress">
            <div style={{ width: `${phase === "reading" ? 100 : progress}%` }} />
          </div>
        </div>
      )}
      {err && (
        <div className="notice bad" role="alert">
          {err}{" "}
          <button className="small" onClick={() => setErr(null)}>
            Close
          </button>
        </div>
      )}

      {editing?.image && (
        <ScanEditor
          draftId={draft.id}
          img={editing.image}
          busy={busy}
          onUse={(e) => void read(editing, e, lang, editing.result?.id)}
          onOriginal={() => void read(editing, null, lang, editing.result?.id)}
          onRetake={() => {
            finish(editing);
            setEditing(null);
            cam.current?.click();
          }}
          onChooseAnother={() => {
            finish(editing);
            setEditing(null);
            pick.current?.click();
          }}
          onCancel={() => {
            finish(editing);
            setEditing(null);
          }}
        />
      )}

      {done.map((h) => {
        const r = h.result!;
        return (
          <div key={h.hold_id} className={"notice " + (r.status === "done" ? "info" : "bad")}>
            <div>
              <strong>{r.name}</strong>
              {r.note ? ` (${r.note})` : ""}:{" "}
              {r.status === "done"
                ? `${r.pages} page(s) read (${(r.methods || []).map((m) => (m === "pdf-text" ? "digital text" : "read from the image")).join(", ")}), ${r.found} value(s) found.`
                : r.message}
            </div>
            {r.engine_note && <div className="small">{r.engine_note}</div>}
            {r.arabic && r.arabic.length > 0 && (
              <details>
                <summary className="small">Arabic text found (for reference, not used in the contract)</summary>
                <div className="small" dir="rtl" lang="ar" style={{ whiteSpace: "pre-wrap" }}>
                  {r.arabic.join("\n")}
                </div>
              </details>
            )}
            {r.text && (
              <details>
                <summary className="small">Show the text that was read</summary>
                {r.text.map((p) => (
                  <div key={p.page} className="small mono" style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>
                    <div className="muted">Page {p.page}</div>
                    {p.lines.map((l, i) => (
                      <div key={i} style={{ color: l.conf < 0.75 ? "#9a5b00" : undefined }}>
                        {l.text}
                      </div>
                    ))}
                  </div>
                ))}
              </details>
            )}
            <div className="row wrap" style={{ marginTop: 6 }}>
              <span className="small">Read again:</span>
              {h.kind === "image" && h.lastEdit !== null && (
                <button className="small" disabled={busy} onClick={() => void read(h, null, lang, r.id)}>
                  with the original photo
                </button>
              )}
              {h.kind === "image" && (
                <button
                  className="small"
                  disabled={busy}
                  onClick={() =>
                    setEditing({ ...h, image: h.image ? { ...h.image, corners: h.lastEdit?.corners || h.image.corners } : undefined })
                  }
                >
                  adjust the photo
                </button>
              )}
              <button className="small" disabled={busy} onClick={() => void read(h, h.lastEdit ?? null, otherLang, r.id)}>
                as {otherLang === "en" ? "English" : "Arabic and English"}
              </button>
              <span className="spacer" />
              <button className="small" onClick={() => finish(h)}>
                Done with this document
              </button>
            </div>
          </div>
        );
      })}
      {onDone && (
        <div className="row end">
          <button onClick={onDone}>Close</button>
        </div>
      )}
    </div>
  );
}
