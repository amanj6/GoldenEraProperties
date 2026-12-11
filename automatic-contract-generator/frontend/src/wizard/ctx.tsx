import { createContext, useContext } from "react";
import type { Status } from "../App";
import type { Draft, DraftData, StepKey } from "../types";

export interface WizardApi {
  draft: Draft;
  server: Draft;
  status: Status;
  update: (fn: (d: DraftData) => DraftData | void) => void;
  action: (fn: (revision: number, id: string) => Promise<any>) => Promise<any>;
  goStep: (s: StepKey) => void;
  setField: (key: string, v: any) => void;
  isConfirmed: (key: string) => boolean;
}

export const WizardCtx = createContext<WizardApi | null>(null);
export const useWizard = () => useContext(WizardCtx)!;
