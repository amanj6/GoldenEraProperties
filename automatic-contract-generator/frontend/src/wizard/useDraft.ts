import { useEffect, useMemo, useSyncExternalStore } from "react";
import { api } from "../api";
import { DraftStore } from "./draftStore";

export type { SaveState } from "./draftStore";

const POLL_MS = 30_000;

/** One draft being edited. All save rules live in DraftStore (see draftStore.ts). */
export function useDraft(draftId: string | null) {
  const store = useMemo(() => new DraftStore(api), [draftId]);
  const s = useSyncExternalStore(store.subscribe, store.getState);

  useEffect(() => {
    if (draftId) void store.load(draftId);
    return () => store.cancelTimers();
  }, [draftId, store]);

  // Notice changes made on another device: every 30 s and whenever the window comes back.
  useEffect(() => {
    if (!draftId) return;
    const check = () => {
      if (document.visibilityState === "visible") void store.refresh();
    };
    const t = window.setInterval(check, POLL_MS);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [draftId, store]);

  // Warn before leaving with edits the server doesn't have yet.
  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => {
      if (store.hasUnsaved || s.saveState === "conflict") e.preventDefault();
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [s.saveState, store]);

  return {
    ...s,
    store,
    update: store.update.bind(store),
    flush: store.flush.bind(store),
    action: store.action.bind(store),
    retry: () => store.save(),
    resolve: store.resolve.bind(store),
  };
}
