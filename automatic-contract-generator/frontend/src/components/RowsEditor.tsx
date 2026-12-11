// Editable list of small records (inventory, utilities, keys, cheque schedule).

export interface Col {
  key: string;
  label: string;
  type?: "text" | "number" | "date" | "select";
  options?: { value: string; label: string }[];
  placeholder?: string;
}

export default function RowsEditor<T extends Record<string, any>>({
  rows,
  cols,
  onChange,
  addLabel,
  empty,
  blank,
}: {
  rows: T[];
  cols: Col[];
  onChange: (rows: T[]) => void;
  addLabel: string;
  empty: string;
  blank: () => T;
}) {
  const set = (i: number, key: string, v: any) => onChange(rows.map((r, j) => (j === i ? { ...r, [key]: v } : r)));
  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= rows.length) return;
    const next = rows.slice();
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };
  return (
    <div className="edit-rows">
      {rows.length === 0 && <p className="small muted">{empty}</p>}
      {rows.map((r, i) => (
        <div className="erow" key={i} style={{ ["--cols" as any]: cols.map((c) => (c.type === "number" ? "0.6fr" : "2fr")).join(" ") + " auto" }}>
          {cols.map((c) =>
            c.type === "select" ? (
              <select key={c.key} aria-label={c.label} value={r[c.key] ?? ""} onChange={(e) => set(i, c.key, e.target.value)}>
                <option value="">{c.label}…</option>
                {c.options!.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                key={c.key}
                aria-label={c.label}
                placeholder={c.placeholder || c.label}
                type={c.type === "number" ? "text" : c.type || "text"}
                inputMode={c.type === "number" ? "numeric" : undefined}
                value={r[c.key] ?? ""}
                onChange={(e) => set(i, c.key, e.target.value)}
              />
            )
          )}
          <div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
            <button className="small ghost" onClick={() => move(i, -1)} aria-label="Move up" disabled={i === 0}>
              ↑
            </button>
            <button className="small ghost" onClick={() => move(i, 1)} aria-label="Move down" disabled={i === rows.length - 1}>
              ↓
            </button>
            <button className="small danger" onClick={() => onChange(rows.filter((_, j) => j !== i))} aria-label="Remove row">
              ✕
            </button>
          </div>
        </div>
      ))}
      <button className="small" onClick={() => onChange([...rows, blank()])}>
        ＋ {addLabel}
      </button>
    </div>
  );
}
