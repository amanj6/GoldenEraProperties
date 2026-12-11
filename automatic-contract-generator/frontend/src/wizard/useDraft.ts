import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import type { Draft, DraftData } from "../types";

export type SaveState = "saved" | "dirty" | "saving" | "error" | "conflict";

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

/**
 * Holds one draft. Edits apply locally at once and are saved shortly after
 * (only for a draft the user has explicitly created). If a save fails the
 * local state is kept and the user can retry; a revision conflict (edited on
 * another device) is reported rather than overwritten.
 */
export function useDraft(draftId: string | null) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [server, setServer] = useState<Draft | null>(null); // last state confirmed by the server
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [loadError, setLoadError] = useState<string | null>(null);
  const cur = useRef<Draft | null>(null);
  const version = useRef(0);
  const timer = useRef<number | null>(null);
  const inflight = useRef<Promise<void> | null>(null);

  const accept = useCallback((d: Draft) => {
    cur.current = d;
    setDraft(d);
    setServer(d);
  }, []);

  useEffect(() => {
    if (!draftId) return;
    api
      .get(`/api/drafts/${draftId}`)
      .then(accept)
      .catch((e) => setLoadError(e instanceof ApiError && e.status === 404 ? "This draft doesn't exist or was deleted." : String(e.message)));
  }, [draftId, accept]);

  const save = useCallback(async (): Promise<void> => {
    if (inflight.current) await inflight.current;
    const d = cur.current;
    if (!d) return;
    const sentVersion = version.current;
    setSaveState("saving");
    const p = (async () => {
      try {
        const res: Draft = await api.put(`/api/drafts/${d.id}`, { revision: d.revision, data: d.data });
        if (version.current === sentVersion) {
          accept(res);
          setSaveState("saved");
        } else {
          // More edits arrived while saving: keep them, adopt the new revision, save again.
          const merged = { ...res, data: cur.current!.data };
          cur.current = merged;
          setDraft(merged);
          setServer(res);
          setSaveState("dirty");
          schedule();
        }
      } catch (e) {
        setSaveState(e instanceof ApiError && e.status === 409 ? "conflict" : "error");
      }
    })();
    inflight.current = p;
    await p;
    inflight.current = null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accept]);

  const schedule = useCallback(() => {
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      timer.current = null;
      save();
    }, 700);
  }, [save]);

  const update = useCallback(
    (fn: (d: DraftData) => DraftData | void) => {
      const d = cur.current;
      if (!d) return;
      const data = clone(d.data);
      const out = fn(data) || data;
      const next = { ...d, data: out };
      cur.current = next;
      version.current++;
      setDraft(next);
      setSaveState("dirty");
      schedule();
    },
    [schedule]
  );

  const flush = useCallback(async () => {
    if (timer.current) {
      window.clearTimeout(timer.current);
      timer.current = null;
      await save();
    } else if (inflight.current) {
      await inflight.current;
    }
  }, [save]);

  /** Run a server action that needs the latest revision (confirm, apply profile, …). */
  const action = useCallback(
    async (fn: (revision: number, id: string) => Promise<any>) => {
      await flush();
      const d = cur.current!;
      const res = await fn(d.revision, d.id);
      const nd: Draft = res?.data && res?.revision ? res : res?.draft;
      if (nd) {
        version.current++;
        accept(nd);
        setSaveState("saved");
      }
      return res;
    },
    [flush, accept]
  );

  const reload = useCallback(async () => {
    if (!cur.current) return;
    const d = await api.get(`/api/drafts/${cur.current.id}`);
    version.current++;
    accept(d);
    setSaveState("saved");
  }, [accept]);

  // Warn before leaving with unsaved edits.
  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => {
      if (saveState === "dirty" || saveState === "saving" || saveState === "error") {
        e.preventDefault();
      }
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [saveState]);

  return { draft, server, saveState, loadError, update, flush, action, reload, setLoaded: accept, retry: save };
}
