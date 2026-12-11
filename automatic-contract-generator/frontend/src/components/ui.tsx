import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";

// ---------- toasts ----------
interface Toast {
  id: number;
  text: string;
  bad?: boolean;
  action?: { label: string; fn: () => void };
}
const ToastCtx = createContext<(t: Omit<Toast, "id">) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

// ---------- dialogs ----------
interface DialogOpts {
  title: string;
  body?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
}
const DialogCtx = createContext<(o: DialogOpts) => Promise<boolean>>(async () => false);
export const useConfirm = () => useContext(DialogCtx);

export function Providers({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [dialog, setDialog] = useState<(DialogOpts & { resolve: (b: boolean) => void }) | null>(null);
  const seq = useRef(0);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = ++seq.current;
    setToasts((xs) => [...xs, { ...t, id }]);
    setTimeout(() => setToasts((xs) => xs.filter((x) => x.id !== id)), t.action ? 9000 : 4500);
  }, []);
  const ask = useCallback(
    (o: DialogOpts) => new Promise<boolean>((resolve) => setDialog({ ...o, resolve })),
    []
  );
  const close = (v: boolean) => {
    dialog?.resolve(v);
    setDialog(null);
  };
  return (
    <ToastCtx.Provider value={push}>
      <DialogCtx.Provider value={ask}>
        {children}
        <div className="toast-wrap" aria-live="polite">
          {toasts.map((t) => (
            <div key={t.id} className={"toast" + (t.bad ? " bad" : "")} role="status">
              <span className="spacer">{t.text}</span>
              {t.action && (
                <button
                  onClick={() => {
                    t.action!.fn();
                    setToasts((xs) => xs.filter((x) => x.id !== t.id));
                  }}
                >
                  {t.action.label}
                </button>
              )}
            </div>
          ))}
        </div>
        {dialog && (
          <Modal onClose={() => close(false)} title={dialog.title}>
            {dialog.body && <div className="stack">{dialog.body}</div>}
            <div className="row end" style={{ marginTop: 18 }}>
              <button onClick={() => close(false)}>{dialog.cancelLabel || "Cancel"}</button>
              <button className={dialog.danger ? "danger solid" : "primary"} onClick={() => close(true)} autoFocus>
                {dialog.confirmLabel || "OK"}
              </button>
            </div>
          </Modal>
        )}
      </DialogCtx.Provider>
    </ToastCtx.Provider>
  );
}

export function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  );
}

export function Choice<T extends string>({
  value,
  options,
  onChange,
  name,
  label,
  id,
}: {
  value: T | null | undefined;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  name: string;
  /** What the group asks, for screen readers (e.g. "Property usage"). */
  label?: string;
  id?: string;
}) {
  return (
    <div className="choice" role="radiogroup" aria-label={label} id={id}>
      {options.map((o) => (
        <label key={o.value} className={value === o.value ? "on" : ""}>
          <input type="radio" name={name} value={o.value} checked={value === o.value} onChange={() => onChange(o.value)} aria-label={o.label} />
          {o.label}
        </label>
      ))}
    </div>
  );
}

export function OverwriteList({ items }: { items: { label: string; current: any; new: any }[] }) {
  return (
    <table className="simple">
      <thead>
        <tr>
          <th>Field</th>
          <th>Now</th>
          <th>Would become</th>
        </tr>
      </thead>
      <tbody>
        {items.map((o, i) => (
          <tr key={i}>
            <td>{o.label}</td>
            <td>{String(o.current ?? "")}</td>
            <td>
              <strong>{String(o.new ?? "")}</strong>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function errorText(e: unknown): string {
  if (e && typeof e === "object" && "message" in e) return String((e as any).message);
  return "Something went wrong.";
}
