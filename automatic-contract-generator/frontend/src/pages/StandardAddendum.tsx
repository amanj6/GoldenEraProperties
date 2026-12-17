import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, useConfirm, useToast } from "../components/ui";

type Kind = "furnished" | "unfurnished";
type Wording = Record<Kind, string[]>;
interface Loaded {
  wording: Wording;
  default: Wording;
  is_default: boolean;
  placeholders: Record<string, string>;
  warnings: string[];
}

const PH = /\{([a-z_]+)\}/g;

/** Problems the server would refuse, shown as you type (the server checks again on save). */
export function lineProblems(kind: Kind, lines: string[], known: string[]): string[] {
  const out: string[] = [];
  lines.forEach((l, i) => {
    const unknown = [...l.matchAll(PH)].map((m) => m[1]).filter((m) => !known.includes(m));
    if (unknown.length) out.push(`Line ${i + 1}: unknown placeholder ${unknown.map((u) => `{${u}}`).join(", ")}.`);
    if (l.includes("{items}") && !l.trimEnd().endsWith("{items}")) out.push(`Line ${i + 1}: {items} must come at the end of its line.`);
  });
  const n = lines.reduce((a, l) => a + (l.match(/\{items\}/g) || []).length, 0);
  if (kind === "furnished" && n !== 1) out.push("The furnished wording needs {items} exactly once, at the end of the hand-over line.");
  if (kind === "unfurnished" && n) out.push("The unfurnished wording can't contain {items}: there is no item list.");
  if (!lines.some((l) => l.trim())) out.push("There are no lines.");
  return out;
}

function Line({
  n,
  text,
  last,
  active,
  onFocus,
  placeholders,
  onChange,
  onMove,
  onRemove,
}: {
  n: number;
  text: string;
  last: boolean;
  active: boolean;
  onFocus: () => void;
  placeholders: Record<string, string>;
  onChange: (t: string) => void;
  onMove: (d: -1 | 1) => void;
  onRemove: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const insert = (ph: string) => {
    const el = ref.current;
    const tag = `{${ph}}`;
    if (!el) return onChange(text + tag);
    const a = el.selectionStart ?? text.length;
    const b = el.selectionEnd ?? text.length;
    onChange(text.slice(0, a) + tag + text.slice(b));
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(a + tag.length, a + tag.length);
    });
  };
  return (
    <li className="wline">
      <span className="wnum" aria-hidden>
        {n}.
      </span>
      <div className="grow stack" style={{ gap: 6 }}>
        <textarea ref={ref} aria-label={`Line ${n}`} value={text} rows={Math.min(8, Math.max(2, Math.ceil(text.length / 90)))} onFocus={onFocus} onChange={(e) => onChange(e.target.value)} />
        <div className="row wrap" style={{ gap: 6 }}>
          {active && (
            <>
              <span className="small muted">Insert:</span>
              {Object.entries(placeholders).map(([k, label]) => (
                <button key={k} className="chip" onClick={() => insert(k)} title={`Insert {${k}}`}>
                  {label}
                </button>
              ))}
            </>
          )}
          <span className="spacer" />
          <button className="small ghost" disabled={n === 1} onClick={() => onMove(-1)} aria-label={`Move line ${n} up`}>
            ↑
          </button>
          <button className="small ghost" disabled={last} onClick={() => onMove(1)} aria-label={`Move line ${n} down`}>
            ↓
          </button>
          <button className="small danger" onClick={onRemove} aria-label={`Remove line ${n}`}>
            Remove
          </button>
        </div>
      </div>
    </li>
  );
}

export default function StandardAddendumPage() {
  const toast = useToast();
  const confirm = useConfirm();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [work, setWork] = useState<Wording | null>(null);
  const [kind, setKind] = useState<Kind>("furnished");
  const [focused, setFocused] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const take = (r: Loaded) => {
    setLoaded(r);
    setWork({ furnished: [...r.wording.furnished], unfurnished: [...r.wording.unfurnished] });
  };
  useEffect(() => {
    api.get("/api/standard-addendum").then(take).catch((e) => setErr(errorText(e)));
  }, []);

  if (err) return <div className="notice bad">{err}</div>;
  if (!loaded || !work) return <p className="muted">Loading…</p>;

  const lines = work[kind];
  const known = Object.keys(loaded.placeholders);
  const problems = lineProblems(kind, lines, known);
  const otherKind: Kind = kind === "furnished" ? "unfurnished" : "furnished";
  const otherProblems = lineProblems(otherKind, work[otherKind], known);
  const dirty = JSON.stringify(work) !== JSON.stringify(loaded.wording);
  const set = (fn: (l: string[]) => string[]) => setWork({ ...work, [kind]: fn([...lines]) });

  async function save() {
    setBusy(true);
    try {
      take(await api.put("/api/standard-addendum", { wording: work }));
      toast({ text: "Saved. New Quick contracts will use this wording." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setBusy(false);
    }
  }
  async function reset() {
    const ok = await confirm({
      title: "Reset to the original wording?",
      body: <p>Both lists (furnished and unfurnished) go back to the original sample wording. Existing drafts and contracts keep their wording.</p>,
      confirmLabel: "Reset",
      danger: true,
    });
    if (!ok) return;
    try {
      take(await api.post("/api/standard-addendum/reset"));
      toast({ text: "Back to the original wording." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  return (
    <div>
      <p className="small" style={{ margin: "0 0 6px" }}>
        <a href="#/new">← Create a contract</a>
      </p>
      <h1>Standard addendum wording</h1>
      <p className="muted" style={{ marginTop: 0 }}>
        Used by new Quick contracts. Existing drafts and contracts keep the wording they started with. Lines are numbered automatically when printed.
      </p>
      <div className="row between wrap" style={{ marginBottom: 14 }}>
        <div className="seg" role="radiogroup" aria-label="Which wording">
          {(["furnished", "unfurnished"] as const).map((k) => (
            <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => (setKind(k), setFocused(null))}>
              {k === "furnished" ? "Furnished" : "Unfurnished"} ({work[k].length})
            </button>
          ))}
        </div>
        <span className="small muted">{loaded.is_default && !dirty ? "Original wording" : dirty ? "Unsaved changes" : "Edited wording"}</span>
      </div>

      <section className="card">
        <ol className="wlines">
          {lines.map((t, i) => (
            <Line
              key={`${kind}-${i}`}
              n={i + 1}
              text={t}
              last={i === lines.length - 1}
              active={focused === i}
              onFocus={() => setFocused(i)}
              placeholders={loaded.placeholders}
              onChange={(v) => set((l) => ((l[i] = v), l))}
              onMove={(d) => set((l) => (([l[i], l[i + d]] = [l[i + d], l[i]]), l))}
              onRemove={() => set((l) => (l.splice(i, 1), l))}
            />
          ))}
        </ol>
        <button onClick={() => set((l) => [...l, ""])}>＋ Add a line</button>
        <p className="small muted">
          Placeholders such as {"{deposit}"} are filled in from each contract. {"{items}"} marks where the furnished item list goes.
        </p>
      </section>

      <details className="card">
        <summary>Preview as printed ({kind})</summary>
        <ol className="wording-list">
          {lines
            .filter((l) => l.trim())
            .map((l, i) => (
              <li key={i}>{l.replace(PH, (_m, k) => (k === "items" ? "" : `[${loaded.placeholders[k] || k}]`))}</li>
            ))}
        </ol>
        {kind === "furnished" && <p className="small muted">The item list is printed under the line with {"{items}"}, as “- TV, Sofa, …”.</p>}
      </details>

      {(problems.length > 0 || otherProblems.length > 0) && (
        <div className="notice bad" role="alert">
          <strong>Can't save yet:</strong>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
            {otherProblems.map((p) => (
              <li key={"o" + p}>
                {otherKind === "furnished" ? "Furnished" : "Unfurnished"}: {p}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!dirty && loaded.warnings.length > 0 && (
        <div className="notice warn">
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {loaded.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="wizard-foot">
        <button className="ghost danger" onClick={reset} disabled={busy}>
          Reset to the original wording
        </button>
        <span className="spacer" />
        {dirty && (
          <button onClick={() => take(loaded)} disabled={busy}>
            Discard changes
          </button>
        )}
        <button className="primary big" disabled={!dirty || busy || problems.length > 0 || otherProblems.length > 0} onClick={save}>
          {busy ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}
