import { createContext, useContext } from "react";
import type { Status } from "../App";
import type { Draft, DraftData, StepKey } from "../types";
import type { SaveState } from "./draftStore";

export interface WizardApi {
  draft: Draft;
  server: Draft;
  status: Status;
  saveState: SaveState;
  update: (fn: (d: DraftData) => DraftData | void) => void;
  action: (fn: (revision: number, id: string) => Promise<any>) => Promise<any>;
  flush: () => Promise<void>;
  /** Go to a step; with a target (field key, "clause:<id>", "inventory"…) scroll to it and focus it. */
  goStep: (s: StepKey, target?: string) => void;
  goTarget: (section: string, target: string) => void;
  setField: (key: string, v: any) => void;
}

export const WizardCtx = createContext<WizardApi | null>(null);
export const useWizard = () => useContext(WizardCtx)!;

/** Where a Fix link lands: field inputs have id "f-<key>"; other blocks carry data-target. */
export function focusTarget(target: string) {
  const el =
    (document.getElementById(`f-${target}`) as HTMLElement | null) ||
    (document.querySelector(`[data-target="${CSS.escape(target)}"]`) as HTMLElement | null);
  if (!el) return false;
  // Open any collapsed section the target sits in, so it can be seen and edited.
  for (let p: HTMLElement | null = el; p; p = p.parentElement) if (p instanceof HTMLDetailsElement) p.open = true;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  const focusable = el.matches("input,select,textarea,button") ? el : (el.querySelector("input,select,textarea,button") as HTMLElement | null);
  focusable?.focus({ preventScroll: true });
  el.classList.add("flash");
  setTimeout(() => el.classList.remove("flash"), 1800);
  return true;
}
