// Holds one draft while it is being edited, and saves it to the server.
//
// Rules this module guarantees (each is unit-tested in draftStore.test.ts):
// * "saved" is only reported after the server accepted the save.
// * A failed save keeps every local edit and reports the problem; nothing is replaced.
// * A server action (fill from profile, accept a suggestion, sign off…) never runs on top of
//   unsaved edits, and edits typed while it runs are re-applied to its result.
// * Changes from another device are merged where they don't overlap. Where they do, the
//   user's own values stay on screen and the user chooses, item by item.

import { ApiError } from "../api";
import type { Draft } from "../types";
import { apply, diff, same, threeWay, type Path } from "./merge";

export type SaveState = "saved" | "dirty" | "saving" | "error" | "conflict";
export type SaveResult = "ok" | "error" | "conflict";

export interface ConflictItem {
  key: string; // path joined with "."
  path: Path;
  mine: unknown;
  theirs: unknown;
}

export interface DraftState {
  draft: Draft | null; // what the user sees (may include unsaved edits)
  server: Draft | null; // the last version the server confirmed
  saveState: SaveState;
  error: string | null;
  conflicts: ConflictItem[];
  loadError: string | null;
  remoteUpdates: number; // bumps when another device's changes were merged in
}

export interface DraftApi {
  get: (url: string) => Promise<any>;
  put: (url: string, body: unknown) => Promise<any>;
}

export class SaveFailed extends Error {
  result: SaveResult;
  constructor(result: SaveResult, message: string) {
    super(message);
    this.result = result;
  }
}

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const errText = (e: unknown) =>
  e instanceof ApiError
    ? e.status === 0
      ? "No connection to the server."
      : e.message
    : e instanceof TypeError
    ? "No connection to the server."
    : "The server didn't respond as expected.";

export class DraftStore {
  private api: DraftApi;
  private delay: number;
  private state: DraftState = {
    draft: null,
    server: null,
    saveState: "saved",
    error: null,
    conflicts: [],
    loadError: null,
    remoteUpdates: 0,
  };
  private listeners = new Set<() => void>();
  private version = 0; // local edit counter
  private savedVersion = 0; // edit counter the server has
  private timer: ReturnType<typeof setTimeout> | null = null;
  private inflight: Promise<SaveResult> | null = null;

  constructor(api: DraftApi, opts: { debounceMs?: number } = {}) {
    this.api = api;
    this.delay = opts.debounceMs ?? 700;
  }

  // --- subscription (for useSyncExternalStore) ---
  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getState = () => this.state;
  private set(patch: Partial<DraftState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((l) => l());
  }

  get hasUnsaved() {
    return this.version !== this.savedVersion;
  }

  private adopt(d: Draft) {
    this.version = this.savedVersion = this.version + 1;
    this.set({ draft: d, server: d, saveState: "saved", error: null, conflicts: [] });
  }

  async load(id: string) {
    try {
      this.adopt(await this.api.get(`/api/drafts/${id}`));
    } catch (e) {
      this.set({ loadError: e instanceof ApiError && e.status === 404 ? "This draft doesn't exist or was deleted." : errText(e) });
    }
  }

  /** For drafts handed over already loaded (e.g. right after creation). */
  setLoaded(d: Draft) {
    this.adopt(d);
  }

  update(fn: (data: Draft["data"]) => Draft["data"] | void) {
    const d = this.state.draft;
    if (!d) return;
    const data = clone(d.data);
    const out = fn(data) || data;
    if (same(out, d.data)) return;
    this.version++;
    this.set({ draft: { ...d, data: out }, saveState: this.state.saveState === "conflict" ? "conflict" : "dirty" });
    this.schedule();
  }

  private schedule() {
    if (this.timer) clearTimeout(this.timer);
    if (this.state.saveState === "conflict") return; // wait for the user's choice
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.save();
    }, this.delay);
  }

  cancelTimers() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  /** Save now. Never throws; returns what happened. */
  save(): Promise<SaveResult> {
    const run = async (): Promise<SaveResult> => {
      if (this.inflight) await this.inflight;
      if (!this.state.draft || !this.state.server) return "ok";
      if (this.state.saveState === "conflict") return "conflict";
      if (!this.hasUnsaved) {
        if (this.state.saveState !== "saved") this.set({ saveState: "saved", error: null });
        return "ok";
      }
      return this.putOnce(0);
    };
    const p = run();
    this.inflight = p;
    p.finally(() => {
      if (this.inflight === p) this.inflight = null;
    });
    return p;
  }

  private async putOnce(depth: number): Promise<SaveResult> {
    const base = this.state.server!;
    const sentVersion = this.version;
    const sent = clone(this.state.draft!.data);
    this.set({ saveState: "saving" });
    let res: Draft;
    try {
      res = await this.api.put(`/api/drafts/${base.id}`, { revision: base.revision, data: sent });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && depth < 2) return this.mergeRemote(depth);
      this.set({ saveState: "error", error: errText(e) });
      return "error";
    }
    this.landed(res, sent, sentVersion);
    return "ok";
  }

  /** The server has `res`; keep any edits made after `sent` was taken. */
  private landed(res: Draft, sent: Draft["data"], sentVersion: number) {
    const later = diff(sent, this.state.draft!.data);
    const draft = later.length ? { ...res, data: apply(res.data, later) } : res;
    this.savedVersion = sentVersion;
    const more = this.version !== sentVersion;
    this.set({ draft, server: res, saveState: more ? "dirty" : "saved", error: null });
    if (more) this.schedule();
  }

  /** Another device saved first. Merge, and ask the user only where both changed the same thing. */
  private async mergeRemote(depth: number): Promise<SaveResult> {
    let theirs: Draft;
    try {
      theirs = await this.api.get(`/api/drafts/${this.state.server!.id}`);
    } catch (e) {
      this.set({ saveState: "error", error: errText(e) });
      return "error";
    }
    const mineData = this.state.draft!.data;
    const { merged, conflicts } = threeWay(this.state.server!.data, mineData, theirs.data);
    const remoteUpdates = this.state.remoteUpdates + 1;
    if (conflicts.length) {
      // Keep the user's own values on screen until they choose.
      const shown = apply(merged, conflicts.map((c) => ({ path: c.path, value: c.mine })));
      this.set({
        draft: { ...theirs, data: shown },
        server: theirs,
        saveState: "conflict",
        error: null,
        conflicts: conflicts.map((c) => ({ ...c, key: c.path.join(".") })),
        remoteUpdates,
      });
      return "conflict";
    }
    this.version++;
    this.set({ draft: { ...theirs, data: merged }, server: theirs, remoteUpdates });
    return this.putOnce(depth + 1);
  }

  /** Settle conflicts: for each item key, keep "mine" or take "theirs". Then save. */
  async resolve(choices: Record<string, "mine" | "theirs">): Promise<SaveResult> {
    const d = this.state.draft;
    if (!d) return "ok";
    const changes = this.state.conflicts.map((c) => ({ path: c.path, value: choices[c.key] === "theirs" ? c.theirs : c.mine }));
    this.version++;
    this.set({ draft: { ...d, data: apply(d.data, changes) }, conflicts: [], saveState: "dirty" });
    return this.save();
  }

  /** Save any pending edits now. Throws SaveFailed if they couldn't be saved. */
  async flush(): Promise<void> {
    this.cancelTimers();
    const r = await this.save();
    if (r !== "ok") throw new SaveFailed(r, r === "conflict" ? "This draft was also changed on another device. Choose which values to keep first." : this.state.error || "Couldn't save.");
  }

  /**
   * Run a server action that needs the latest revision and returns the updated draft.
   * Unsaved edits are saved first; if that fails the action is not run (SaveFailed).
   */
  async action<T = any>(fn: (revision: number, id: string) => Promise<T>): Promise<T> {
    await this.flush();
    const sentVersion = this.version;
    const before = clone(this.state.draft!.data);
    const res: any = await fn(this.state.server!.revision, this.state.server!.id);
    const nd: Draft | undefined = res?.data && typeof res?.revision === "number" ? res : res?.draft;
    if (nd) this.landed(nd, before, sentVersion);
    return res;
  }

  /** Check for changes made on another device (polling / window focus). */
  async refresh(): Promise<void> {
    const s = this.state.server;
    if (!s || this.inflight || this.state.saveState === "conflict") return;
    let latest: Draft;
    try {
      latest = await this.api.get(`/api/drafts/${s.id}`);
    } catch {
      return; // offline: try again later
    }
    if (latest.revision === this.state.server?.revision) return;
    if (!this.hasUnsaved) {
      this.adopt(latest);
      this.set({ remoteUpdates: this.state.remoteUpdates + 1 });
      return;
    }
    this.cancelTimers();
    await this.mergeRemote(0);
  }
}
