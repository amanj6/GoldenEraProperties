import AddDocument from "../components/AddDocument";
import { FIELD, type Suggestion } from "../types";
import { useWizard } from "./ctx";
import { SuggestionCard } from "./FieldInput";

/** Suggestions waiting for a decision, grouped by field; documents that disagree are marked. */
export function PendingSuggestions() {
  const { draft } = useWizard();
  const sugg = draft.data.suggestions.filter((s) => s.status === "pending");
  const byField = new Map<string, Suggestion[]>();
  for (const s of sugg) byField.set(s.field, [...(byField.get(s.field) || []), s]);
  return (
    <div className="card">
      <h2>Found in the documents ({sugg.length})</h2>
      {sugg.length === 0 && (
        <p className="small muted">
          Nothing waiting. “Use this” puts a value straight into the draft; you can still edit it, and you review everything once at the end.
        </p>
      )}
      {[...byField.entries()].map(([field, list]) => {
        const cur = draft.data.fields[field]?.v;
        const vals = new Set(list.map((s) => JSON.stringify(s.value)));
        if (cur !== null && cur !== undefined && cur !== "") vals.add(JSON.stringify(cur));
        const conflict = vals.size > 1;
        return (
          <div key={field} style={{ marginBottom: 14 }}>
            {conflict && (
              <div className="notice warn small">
                <strong>{FIELD[field].label}</strong>: the documents disagree{cur ? ` (the draft has “${cur}”)` : ""}. Choose the right one or dismiss
                the others; nothing is replaced without asking.
              </div>
            )}
            {list.map((s) => (
              <SuggestionCard key={s.id} s={s} conflict={conflict} />
            ))}
          </div>
        );
      })}
    </div>
  );
}

/** Step 1 (optional): add documents, or skip and type everything in. */
export default function StepIntake() {
  const { draft, goStep } = useWizard();
  return (
    <div className="stack">
      <div className="card stack">
        <div className="row between wrap">
          <h2 style={{ margin: 0 }}>Documents (optional)</h2>
          <button onClick={() => goStep("parties")}>Skip, I'll type it in →</button>
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          Have an ID, passport, title deed, Ejari or an earlier contract? Add it and the details found are offered for the right fields. You can
          also add documents later from any step with “Add document”, and type anything they don't cover.
        </p>
        <AddDocument />
        {draft.data.uploads.length > 0 && (
          <p className="small muted" style={{ margin: 0 }}>
            Read for this draft: {draft.data.uploads.map((u: any) => u.name).join(", ")} (files aren't kept).
          </p>
        )}
      </div>
      <PendingSuggestions />
    </div>
  );
}
