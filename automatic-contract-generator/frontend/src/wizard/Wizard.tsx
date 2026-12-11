import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { go, type Status } from "../App";
import { errorText, useToast } from "../components/ui";
import { STEPS, type StepKey } from "../types";
import { WizardCtx, type WizardApi } from "./ctx";
import StepAddendum from "./StepAddendum";
import StepExport from "./StepExport";
import StepIntake, { IntakeChoice } from "./StepIntake";
import StepParties from "./StepParties";
import StepProperty from "./StepProperty";
import StepReview from "./StepReview";
import StepTerms from "./StepTerms";
import { useDraft } from "./useDraft";

function SaveIndicator({ state, onRetry, onReload }: { state: string; onRetry: () => void; onReload: () => void }) {
  if (state === "saved") return <span className="savestate">✓ Saved</span>;
  if (state === "saving") return <span className="savestate">Saving…</span>;
  if (state === "dirty") return <span className="savestate">Unsaved changes…</span>;
  if (state === "conflict")
    return (
      <span className="savestate bad">
        Changed on another device.{" "}
        <button className="small" onClick={onReload}>
          Load latest
        </button>
      </span>
    );
  return (
    <span className="savestate bad">
      Couldn't save. Your changes are kept here.{" "}
      <button className="small" onClick={onRetry}>
        Retry
      </button>
    </span>
  );
}

export default function Wizard({ draftId, step, status }: { draftId: string | null; step?: StepKey; status: Status }) {
  const d = useDraft(draftId);
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const current: StepKey = step && STEPS.some((s) => s.key === step) ? step : "parties";

  const goStep = useCallback(
    async (s: StepKey) => {
      await d.flush();
      if (d.draft) go(`/draft/${d.draft.id}/${s}`);
      window.scrollTo({ top: 0 });
    },
    [d]
  );

  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [current]);

  // New tenancy: nothing is saved until the user explicitly starts the draft.
  if (!draftId) {
    const start = async (mode: "manual" | "upload" | "both") => {
      setCreating(true);
      try {
        const nd = await api.post("/api/drafts", { doc_type: "tenancy", intake_mode: mode });
        go(`/draft/${nd.id}/${mode === "manual" ? "parties" : "intake"}`);
      } catch (e) {
        toast({ text: errorText(e), bad: true });
      } finally {
        setCreating(false);
      }
    };
    return (
      <div>
        <h1>New tenancy contract</h1>
        <p className="muted">
          Fills the standard Dubai tenancy form (3 pages) and an optional English addendum. The result is an unsigned draft for the parties to check and
          sign. It is not an Ejari registration.
        </p>
        <IntakeChoice onStart={start} busy={creating} ocr={status.ocr_available} />
      </div>
    );
  }

  if (d.loadError) return <div className="notice bad">{d.loadError}</div>;
  if (!d.draft || !d.server) return <p className="muted">Loading draft…</p>;

  const api_: WizardApi = {
    draft: d.draft,
    server: d.server,
    status,
    update: d.update,
    action: d.action,
    goStep,
    setField: (key, v) =>
      d.update((data) => {
        data.fields[key] = { v, src: { type: "manual" } };
        if (key === "owner_name" && data.parties.lessor_same_as_owner) data.fields.lessor_name = { v, src: { type: "manual", label: "Same as owner" } };
      }),
    isConfirmed: (key) => {
      const local = d.draft!.data.fields[key]?.v;
      const srv = d.server!.data.fields[key]?.v;
      return !!d.server!.status.fields[key] && JSON.stringify(local) === JSON.stringify(srv);
    },
  };

  const idx = STEPS.findIndex((s) => s.key === current);
  const iss = d.server.issues;
  const counts: Record<string, number> = { parties: 0, property: 0, terms: 0, addendum: iss.clauses.length };
  for (const x of [...iss.missing, ...iss.unconfirmed, ...iss.invalid]) counts[x.section] = (counts[x.section] || 0) + 1;

  return (
    <WizardCtx.Provider value={api_}>
      <div className="row between" style={{ marginBottom: 6 }}>
        <div style={{ minWidth: 0 }}>
          <div className="small muted">Tenancy draft</div>
          <h1 style={{ fontSize: "1.25rem", overflow: "hidden", textOverflow: "ellipsis" }}>{d.draft.title}</h1>
        </div>
        <SaveIndicator state={d.saveState} onRetry={d.retry} onReload={d.reload} />
      </div>
      <div className="steps" role="tablist" aria-label="Steps">
        {STEPS.map((s, i) => (
          <button key={s.key} role="tab" aria-selected={s.key === current} className={s.key === current ? "active" : ""} onClick={() => goStep(s.key)}>
            <span className="n">{i + 1}</span> {s.label}
            {counts[s.key] ? <span className="pill-count">{counts[s.key]}</span> : null}
          </button>
        ))}
      </div>
      {current === "intake" && <StepIntake />}
      {current === "parties" && <StepParties />}
      {current === "property" && <StepProperty />}
      {current === "terms" && <StepTerms />}
      {current === "addendum" && <StepAddendum />}
      {current === "review" && <StepReview />}
      {current === "export" && <StepExport />}
      <div className="wizard-foot">
        <button onClick={() => (idx > 0 ? goStep(STEPS[idx - 1].key) : go("/drafts"))}>← {idx > 0 ? "Back" : "Drafts"}</button>
        <span className="spacer" />
        <button
          onClick={async () => {
            await d.flush();
            toast({ text: "Draft saved to your account." });
          }}
        >
          Save draft
        </button>
        {idx < STEPS.length - 1 && (
          <button className="primary" onClick={() => goStep(STEPS[idx + 1].key)}>
            Next: {STEPS[idx + 1].label} →
          </button>
        )}
      </div>
    </WizardCtx.Provider>
  );
}
