import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText } from "./ui";

export type Corners = [number, number][];
export interface ScanEdit {
  corners: Corners;
  rotate: number;
  tilt: number;
  enhance: "gentle" | "off";
}
export interface HeldImage {
  hold_id: string;
  name: string;
  preview: string;
  width: number;
  height: number;
  corners: Corners;
  edges_found: boolean;
}

export const WHOLE: Corners = [
  [0, 0],
  [1, 0],
  [1, 1],
  [0, 1],
];

const NAMES = ["top-left", "top-right", "bottom-right", "bottom-left"];

/**
 * Scanner-style editor: drag the four corners, rotate, tilt, gentle enhancement, compare.
 * The server does the image work on the full-resolution original, so the phone and laptop
 * get the same result.
 */
export default function ScanEditor({
  draftId,
  img,
  onUse,
  onOriginal,
  onRetake,
  onChooseAnother,
  onCancel,
  busy,
}: {
  draftId: string;
  img: HeldImage;
  onUse: (e: ScanEdit) => void;
  onOriginal: () => void;
  onRetake: () => void;
  onChooseAnother: () => void;
  onCancel: () => void;
  busy: boolean;
}) {
  const [corners, setCorners] = useState<Corners>(img.corners);
  const [rotate, setRotate] = useState(0);
  const [tilt, setTilt] = useState(0);
  const [enhance, setEnhance] = useState<"gentle" | "off">("gentle");
  const [view, setView] = useState<"adjust" | "result">("adjust");
  const [result, setResult] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<number | null>(null);
  const edit: ScanEdit = { corners, rotate, tilt, enhance };

  // The result view always shows the current settings.
  useEffect(() => {
    if (view !== "result") return;
    let live = true;
    setLoading(true);
    setErr(null);
    api
      .post(`/api/drafts/${draftId}/scans/${img.hold_id}/preview`, edit)
      .then((r) => live && setResult(r.preview))
      .catch((e) => live && setErr(errorText(e)))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, JSON.stringify(edit)]);

  function point(e: React.PointerEvent): [number, number] | null {
    const r = box.current?.getBoundingClientRect();
    if (!r) return null;
    const x = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    const y = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
    return [Math.round(x * 10000) / 10000, Math.round(y * 10000) / 10000];
  }
  function move(e: React.PointerEvent) {
    if (drag.current === null) return;
    const p = point(e);
    if (!p) return;
    setCorners((cs) => cs.map((c, i) => (i === drag.current ? p : c)) as Corners);
  }
  function nudge(i: number, key: string) {
    const step = 0.01;
    const d: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (!d[key]) return false;
    setCorners((cs) =>
      cs.map((c, j) => (j === i ? [Math.min(1, Math.max(0, c[0] + d[key][0])), Math.min(1, Math.max(0, c[1] + d[key][1]))] : c)) as Corners
    );
    return true;
  }

  const poly = corners.map(([x, y]) => `${x * 100},${y * 100}`).join(" ");
  return (
    <div className="stack scan-editor">
      <div className="row between">
        <strong>Adjust the photo</strong>
        <div className="seg" role="group" aria-label="Show">
          <button className={view === "adjust" ? "on" : ""} aria-pressed={view === "adjust"} onClick={() => setView("adjust")}>
            Original
          </button>
          <button className={view === "result" ? "on" : ""} aria-pressed={view === "result"} onClick={() => setView("result")}>
            {enhance === "gentle" ? "Enhanced" : "Straightened"}
          </button>
        </div>
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        {view === "adjust"
          ? img.edges_found
            ? "The document's edges were found. Drag the corners to fix them if needed."
            : "No clear edges were found, so the whole photo is selected. Drag the corners to the document's corners."
          : "This is what will be read. Switch back to Original to compare or adjust."}
      </p>

      {view === "adjust" ? (
        <div
          ref={box}
          className="scan-stage"
          onPointerMove={move}
          onPointerUp={() => (drag.current = null)}
          onPointerCancel={() => (drag.current = null)}
          onPointerLeave={() => (drag.current = null)}
        >
          <img src={`data:image/jpeg;base64,${img.preview}`} alt="The photo you chose" draggable={false} />
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
            <polygon points={poly} className="scan-poly" />
          </svg>
          {corners.map(([x, y], i) => (
            <button
              key={i}
              className="scan-handle"
              style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
              aria-label={`Move the ${NAMES[i]} corner (arrow keys)`}
              onPointerDown={(e) => {
                (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
                drag.current = i;
              }}
              onPointerMove={move}
              onPointerUp={() => (drag.current = null)}
              onKeyDown={(e) => nudge(i, e.key) && e.preventDefault()}
            />
          ))}
        </div>
      ) : (
        <div className="scan-result">
          {loading && <p className="muted small">Preparing the preview…</p>}
          {err && <div className="notice bad">{err}</div>}
          {result && !loading && <img src={`data:image/jpeg;base64,${result}`} alt="The straightened photo that will be read" />}
        </div>
      )}

      <div className="row wrap">
        <button className="small" onClick={() => setRotate((r) => (r + 270) % 360)} aria-label="Turn left">
          ⟲ Turn left
        </button>
        <button className="small" onClick={() => setRotate((r) => (r + 90) % 360)} aria-label="Turn right">
          ⟳ Turn right
        </button>
        <label className="small row" style={{ gap: 6 }}>
          Tilt
          <input type="range" min={-10} max={10} step={0.5} value={tilt} onChange={(e) => setTilt(Number(e.target.value))} aria-label="Fine tilt in degrees" />
          <span className="mono">{tilt > 0 ? "+" : ""}{tilt}°</span>
        </label>
        <label className="check small">
          <input type="checkbox" checked={enhance === "gentle"} onChange={(e) => setEnhance(e.target.checked ? "gentle" : "off")} />
          <span>Gentle enhancement (evens out light and shadows)</span>
        </label>
        <button className="small" onClick={() => setCorners(img.corners)}>
          Reset corners
        </button>
        <button className="small" onClick={() => setCorners(WHOLE)}>
          Whole photo
        </button>
      </div>
      {rotate !== 0 && <p className="small muted" style={{ margin: 0 }}>Turned {rotate}° (shown in the {enhance === "gentle" ? "Enhanced" : "Straightened"} view).</p>}

      <div className="row wrap">
        <button className="primary" disabled={busy} onClick={() => onUse(edit)}>
          {busy ? "Reading…" : "Use this"}
        </button>
        <button disabled={busy} onClick={onOriginal}>
          Use original
        </button>
        <button disabled={busy} onClick={onRetake}>
          Retake
        </button>
        <button disabled={busy} onClick={onChooseAnother}>
          Choose another file
        </button>
        <span className="spacer" />
        <button className="small" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}
