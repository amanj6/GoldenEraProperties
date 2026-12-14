import { Choice } from "./ui";

export type IdKind = "emirates_id" | "other";
export interface IdInfo {
  type: IdKind;
  doc: "passport" | "national_id";
  country: string;
}

export const ID_DOC_LABEL = { passport: "Passport", national_id: "National ID card" } as const;

/** "Emirates ID" or "Passport or ID from another country", plus which document and country. */
export function IdTypePicker({ name, value, onChange }: { name: string; value: IdInfo; onChange: (v: IdInfo) => void }) {
  return (
    <div className="stack" style={{ gap: 8 }}>
      <span className="lbl">ID document</span>
      <Choice
        name={`${name}-idtype`}
        label="ID document"
        value={value.type}
        onChange={(type) => onChange({ ...value, type })}
        options={[
          { value: "emirates_id", label: "Emirates ID" },
          { value: "other", label: "Passport or ID from another country" },
        ]}
      />
      {value.type === "other" && (
        <div className="grid2">
          <label className="field">
            <span className="lbl">Which document?</span>
            <select value={value.doc} onChange={(e) => onChange({ ...value, doc: e.target.value as IdInfo["doc"] })}>
              <option value="passport">Passport</option>
              <option value="national_id">National ID card</option>
            </select>
          </label>
          <label className="field">
            <span className="lbl">Issuing country</span>
            <input
              value={value.country}
              maxLength={40}
              placeholder="e.g. India"
              onChange={(e) => onChange({ ...value, country: e.target.value })}
            />
            <div className="help">Printed with the number, e.g. “Passport N1234567 (India)”.</div>
          </label>
        </div>
      )}
    </div>
  );
}

export function otherIdCheck(v: string): string | null {
  if (/[؀-ۿ]/.test(v)) return "Enter the number in English letters and digits, as printed on the document.";
  if (!/^[A-Za-z0-9][A-Za-z0-9 \-/]{2,28}[A-Za-z0-9]$/.test(v.trim()))
    return "A passport or ID number is 4 to 30 letters and digits (dashes and spaces allowed).";
  return null;
}
