import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { go, type Status } from "../App";
import { errorText, Modal, useToast } from "../components/ui";
import { formatDate, timeAgo } from "../format";
import { FIELD, QUICK_STEPS, STEPS, type Draft, type Progress, type QuickStep, type StepKey } from "../types";
import StepAddendumQuick from "../quick/StepAddendumQuick";
import StepDetails from "../quick/StepDetails";
import StepFinal from "../quick/StepFinal";
import { focusTarget, WizardCtx, type WizardApi } from "./ctx";
import type { ConflictItem } from "./draftStore";
import StepAddendum from "./StepAddendum";
import AddDocument from "../components/AddDocument";
import StepIntake from "./StepIntake";
import StepParties from "./StepParties";
import StepProperty from "./StepProperty";
import StepReview from "./StepReview";
import StepTerms from "./StepTerms";
import { useDraft } from "./useDraft";

// ---------- save status ----------

function SaveStatus({ state, error, onRetry }: { state: string; error: string | null; onRetry: () => void }) {
  if (state === "saved") return <span className="savestate ok">✓ All changes saved</span>;
  if (state === "saving") return <span className="savestate">Saving…</span>;
  if (state === "dirty") return <span className="savestate">Saving shortly…</span>;
  if (state === "conflict") return <span className="savestate bad">Also changed on another device: choose what to keep</span>;
  return (
    <span className="savestate bad" role="alert">
      Not saved{error ? `: ${error.replace(/[.\s]+$/, "")}` : ""}. Your changes are still here.{" "}
      <button className="small" onClick={onRetry}>
        Retry
      </button>
    </span>
  );
}

// ---------- conflicts with another device ----------

function conflictLabel(c: ConflictItem): string {
  const p = c.path;
  if (p[0] === "fields" && p[1] && FIELD[p[1]]) return FIELD[p[1]].label;
  const names: Record<string, string> = {
    clauses: "Additional terms (the clause list)",
    "inventory.items": "Inventory items",
    "inventory.include": "Include an inventory",
    "property.utilities": "Utilities",
    "property.keys": "Keys and access devices",
    "property.furnishing": "Furnishing",
    "property.handover_notes": "Condition notes",
    "payment.schedule": "Payment schedule",
    "page3.lines": "Page 3 lines",
  };
  return names[p.join(".")] || names[p.slice(0, 2).join(".")] || p.join(" › ");
}

function showValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "(blank)";
  if (Array.isArray(v)) return `${v.length} item(s)`;
  if (typeof v === "object") return "changed details";
  return String(v);
}

function ConflictChooser({ items, onDone }: { items: ConflictItem[]; onDone: (c: Record<string, "mine" | "theirs">) => void }) {
  const [choice, setChoice] = useState<Record<string, "mine" | "theirs">>(() => Object.fromEntries(items.map((c) => [c.key, "mine"])));
  return (
    <Modal title="This draft was also changed on another device" onClose={() => {}}>
      <p className="small">
        Everything that didn't clash has been combined. For these, choose which version to keep. Nothing has been overwritten yet.
      </p>
      <div className="stack">
        {items.map((c) => (
          <fieldset key={c.key} className="conflict-row">
            <legend>{conflictLabel(c)}</legend>
            {(["mine", "theirs"] as const).map((side) => (
              <label key={side} className={"check" + (choice[c.key] === side ? " on" : "")}>
                <input
                  type="radio"
                  name={`cf-${c.key}`}
                  checked={choice[c.key] === side}
                  onChange={() => setChoice({ ...choice, [c.key]: side })}
                  aria-label={`${side === "mine" ? "Keep this device's" : "Use the other device's"} ${conflictLabel(c)}`}
                />
                <span>
                  <strong>{side === "mine" ? "This device" : "Other device"}:</strong> {showValue(side === "mine" ? c.mine : c.theirs)}
                </span>
              </label>
            ))}
          </fieldset>
        ))}
      </div>
      <div className="row end" style={{ marginTop: 16 }}>
        <button className="primary" onClick={() => onDone(choice)}>
          Keep my choices and save
        </button>
      </div>
    </Modal>
  );
}

// ---------- step progress ----------

function quickMarks(d: Draft): Record<string, StepMark> {
  const iss = d.issues;
  let details = iss.conflicts.length;
  let addendum = iss.clauses.length;
  for (const x of [...iss.missing, ...iss.invalid]) (x.section === "addendum" ? addendum++ : details++);
  const p: Progress = d.progress;
  const mark = (n: number): StepMark => ({ done: n === 0, note: n ? `${n} to add` : "" });
  return {
    details: mark(details),
    addendum: mark(addendum),
    review: { done: p.state === "created", note: p.state === "changed" ? `${p.changed} changed` : p.state === "ready" ? "Ready" : "" },
  };
}

type StepMark = { done: boolean; note: string };

function stepMarks(d: Draft): Record<string, StepMark> {
  const iss = d.issues;
  const n: Record<string, number> = { parties: 0, property: 0, terms: 0, addendum: iss.clauses.length };
  for (const x of [...iss.missing, ...iss.invalid]) n[x.section] = (n[x.section] || 0) + 1;
  for (const c of iss.conflicts) n[FIELD[c.field]?.section || "parties"] = (n[FIELD[c.field]?.section || "parties"] || 0) + 1;
  const mark = (k: string): StepMark => ({ done: (n[k] || 0) === 0, note: n[k] ? `${n[k]} to add` : "" });
  const p: Progress = d.progress;
  const pending = d.data.suggestions.filter((s) => s.status === "pending").length;
  return {
    intake: { done: d.data.uploads.length > 0 && pending === 0, note: pending ? `${pending} to check` : "" },
    parties: mark("parties"),
    property: mark("property"),
    terms: mark("terms"),
    addendum: mark("addendum"),
    review: {
      done: p.state === "created",
      note: p.state === "changed" ? `${p.changed} changed` : p.state === "created" ? "" : p.state === "ready" ? "Ready" : "",
    },
  };
}

function StepRail({ steps, current, marks, onGo }: { steps: typeof STEPS[number][]; current: StepKey; marks: Record<string, StepMark>; onGo: (s: StepKey) => void }) {
  const idx = steps.findIndex((s) => s.key === current);
  return (
    <>
      <ol className="rail" aria-label="Steps">
        {steps.map((s, i) => {
          const m = marks[s.key];
          const cls = ["rail-step", s.key === current ? "current" : "", m?.done && s.key !== current ? "done" : ""].join(" ");
          return (
            <li key={s.key} className={cls}>
              <button onClick={() => onGo(s.key)} aria-current={s.key === current ? "step" : undefined} aria-label={`Step ${i + 1}: ${s.label}${m?.done ? ", done" : m?.note ? `, ${m.note}` : ""}`}>
                <span className="rail-dot" aria-hidden>
                  {m?.done && s.key !== current ? "✓" : i + 1}
                </span>
                <span className="rail-label">{s.label}</span>
                {m?.note && !m.done && <span className="rail-note">{m.note}</span>}
              </button>
            </li>
          );
        })}
      </ol>
      <div className="rail-compact" aria-hidden>
        Step {idx + 1} of {steps.length} · <strong>{steps[idx]?.label}</strong>
        {marks[current]?.note && !marks[current]?.done ? <span className="rail-note"> · {marks[current].note}</span> : null}
      </div>
    </>
  );
}

// ---------- start screen: new, continue, renew ----------

interface Row {
  id: string;
  title: string;
  updated_at: string;
  progress: Progress;
}

function progressText(p: Progress) {
  if (p.state === "created") return `Created ${p.signed_at ? formatDate(p.signed_at.slice(0, 10)) : ""}`;
  if (p.state === "changed") return `Changed since it was created (${p.changed})`;
  if (p.state === "ready") return "Ready to review";
  return p.open_items ? `Needs ${p.open_items} detail${p.open_items === 1 ? "" : "s"}` : "In progress";
}

function StartScreen(_props: { status: Status }) {
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [rows, setRows] = useState<Row[] | null>(null);
  useEffect(() => {
    api.get("/api/drafts").then(setRows).catch(() => setRows([]));
  }, []);
  const start = async (flow: "quick" | "full" = "full") => {
    setCreating(true);
    try {
      const nd = await api.post("/api/drafts", { doc_type: "tenancy", flow });
      go(`/draft/${nd.id}/${flow === "quick" ? "details" : "intake"}`);
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    } finally {
      setCreating(false);
    }
  };
  const renew = async (id: string) => {
    try {
      const d = await api.post(`/api/drafts/${id}/duplicate`);
      toast({ text: "Renewal copy created. Update the dates and rent, then review and create it.", info: true });
      go(`/draft/${d.id}/terms`);
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  };
  const open = (rows || []).filter((r) => r.progress.state !== "created").slice(0, 4);
  const done = (rows || []).filter((r) => r.progress.state === "created").slice(0, 4);
  return (
    <div>
      <h1>Tenancy contracts</h1>
      <p className="lead muted">Fills the standard Dubai tenancy form and an English addendum, ready to print and sign.</p>
      <div className="start-grid">
        <section className="card">
          <h2>Create a contract</h2>
          <div className="stack">
            <button className="primary big start-btn quick-start" disabled={creating} onClick={() => void start("quick")}>
              <span className="quick-title">{creating ? "Creating…" : "Quick contract"}</span>
              <span className="quick-sub">3 steps: details, addendum, review. Uses the standard addendum.</span>
            </button>
            <button className="start-btn flex-start" disabled={creating} onClick={() => void start("full")}>
              <span className="quick-title">Flexible contract: more options</span>
              <span className="quick-sub">Choose your own terms, utilities, inventory, keys and payment schedule.</span>
            </button>
            <p className="small muted" style={{ margin: 0 }}>Both save as you go, so you can finish on another device.</p>
          </div>
        </section>
        <div className="stack">
          <section className="card">
            <h2>Continue a draft</h2>
            {rows === null && <p className="muted">Loading…</p>}
            {rows && open.length === 0 && <p className="muted small">No drafts in progress.</p>}
            {open.map((r) => (
              <button key={r.id} className="list-button" onClick={() => go(`/draft/${r.id}`)}>
                <span className="title">{r.title}</span>
                <span className="small muted">
                  {progressText(r.progress)} · edited {timeAgo(r.updated_at)}
                </span>
              </button>
            ))}
            {rows && rows.length > 0 && (
              <a className="small more-link" href="#/drafts">
                All drafts →
              </a>
            )}
          </section>
          <section className="card">
            <h2>Renew a contract</h2>
            {rows && done.length === 0 && <p className="muted small">Contracts you create appear here, ready to copy for a renewal.</p>}
            {done.map((r) => (
              <div key={r.id} className="list-item">
                <div className="grow">
                  <div className="title">{r.title}</div>
                  <div className="small muted">{progressText(r.progress)}</div>
                </div>
                <button className="small" onClick={() => renew(r.id)}>
                  Renew
                </button>
              </div>
            ))}
          </section>
        </div>
      </div>
    </div>
  );
}

// ---------- the wizard ----------

export default function Wizard({ draftId, step, status }: { draftId: string | null; step?: StepKey; status: Status }) {
  const d = useDraft(draftId);
  const toast = useToast();
  const [stepErr, setStepErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pendingTarget = useRef<string | null>(null);
  const remote = useRef(0);

  const [adding, setAdding] = useState(false);
  const quick = d.draft?.data.flow === "quick";
  const visible: { key: string; label: string }[] = quick ? [...QUICK_STEPS] : [...STEPS];
  const requested = step === ("export" as any) ? "review" : step || (quick ? "details" : "parties");
  const current = (visible.some((s) => s.key === requested) ? requested : visible[quick ? 0 : 1].key) as any as StepKey | QuickStep;

  const goStep = useCallback(
    (s: StepKey, target?: string) => {
      pendingTarget.current = target || null;
      setStepErr(null);
      if (d.draft) go(`/draft/${d.draft.id}/${s}`);
      if (!target) window.scrollTo({ top: 0 });
    },
    [d.draft]
  );

  // After a step renders, land on the requested field (Fix links).
  useEffect(() => {
    const t = pendingTarget.current;
    if (!t) return;
    const id = window.setTimeout(() => {
      if (focusTarget(t)) pendingTarget.current = null;
    }, 120);
    return () => window.clearTimeout(id);
  }, [current, d.draft?.revision]);

  useEffect(() => {
    if (d.remoteUpdates > remote.current) {
      if (remote.current > 0 || d.remoteUpdates > 0) toast({ text: "Updated with changes made on another device.", info: true });
      remote.current = d.remoteUpdates;
    }
  }, [d.remoteUpdates, toast]);

  if (!draftId) return <StartScreen status={status} />;
  if (d.loadError) return <div className="notice bad">{d.loadError}</div>;
  if (!d.draft || !d.server) return <p className="muted">Loading draft…</p>;

  const api_: WizardApi = {
    draft: d.draft,
    server: d.server,
    status,
    saveState: d.saveState,
    update: d.update,
    action: d.action,
    flush: d.flush,
    goStep,
    goTarget: (section, target) =>
      goStep((quick ? (section === "addendum" ? "addendum" : "details") : section === "intake" ? "intake" : section) as StepKey, target),
    setField: (key, v) =>
      d.update((data) => {
        data.fields[key] = { v, src: { type: "manual" } };
        if (key === "owner_name" && data.parties.lessor_same_as_owner) data.fields.lessor_name = { v, src: { type: "manual", label: "Same as owner" } };
      }),
  };

  const idx = visible.findIndex((s) => s.key === current);
  const next = visible[idx + 1];
  const marks = quick ? quickMarks(d.server) : stepMarks(d.server);

  async function saveAndContinue() {
    setBusy(true);
    setStepErr(null);
    try {
      await d.flush();
      if (next) goStep(next.key as StepKey);
      else toast({ text: "Saved." });
    } catch (e) {
      setStepErr(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <WizardCtx.Provider value={api_}>
      <div className="wizard-head">
        <div style={{ minWidth: 0 }}>
          <div className="small muted">{quick ? "Quick contract" : "Flexible contract"}</div>
          <h1 className="draft-title">{d.draft.title}</h1>
        </div>
        <div className="row" style={{ gap: 8 }}>
          {current !== "intake" && !quick && (
            <button className="small" onClick={() => setAdding(true)}>
              ＋ Add document
            </button>
          )}
          <SaveStatus state={d.saveState} error={d.error} onRetry={() => void d.retry()} />
        </div>
      </div>
      {adding && (
        <Modal title="Add a document" onClose={() => setAdding(false)}>
          <AddDocument onDone={() => setAdding(false)} />
          <p className="small muted">Values found appear under their fields on each step, ready to use or dismiss.</p>
        </Modal>
      )}
      <StepRail steps={visible as any} current={current as StepKey} marks={marks} onGo={(s) => goStep(s)} />
      {quick ? (
        <>
          {current === "details" && <StepDetails />}
          {current === "addendum" && <StepAddendumQuick />}
          {current === "review" && <StepFinal />}
        </>
      ) : (
        <>
          {current === "intake" && <StepIntake />}
          {current === "parties" && <StepParties />}
          {current === "property" && <StepProperty />}
          {current === "terms" && <StepTerms />}
          {current === "addendum" && <StepAddendum />}
          {current === "review" && <StepReview />}
        </>
      )}
      <div className="wizard-foot">
        <button onClick={() => (idx > 0 ? goStep(visible[idx - 1].key as StepKey) : go("/new"))}>← {idx > 0 ? "Back" : "Start"}</button>
        <span className="spacer" />
        {stepErr && (
          <span className="err" role="alert">
            Couldn't save: {stepErr} Your changes are still here.
          </span>
        )}
        {next && (
          <button className="primary big" disabled={busy} onClick={saveAndContinue}>
            {busy ? "Saving…" : `Save and continue →`}
          </button>
        )}
      </div>
      {d.saveState === "conflict" && d.conflicts.length > 0 && <ConflictChooser items={d.conflicts} onDone={(c) => void d.resolve(c)} />}
    </WizardCtx.Provider>
  );
}
