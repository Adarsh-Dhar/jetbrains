export type MatchDetails = {
  Opponent?: string;
  "Our team"?: string;
  Tournament?: string;
  Patch?: string;
  Game?: string;
  Format?: string;
  Side?: string;
  "Scheduled start"?: string;
};

export type StrategyPlan = {
  id: string;
  match: MatchDetails;
  brief: string;
  one: Record<string, string>;
  ai?: Record<string, unknown>;
  aiSource?: Record<string, unknown>;
  l: Record<string, Array<Record<string, unknown>>>;
  q?: Array<{ q: string; a?: string }>;
  version?: number;
  approved?: { by?: string; at?: number } | null;
  history?: unknown[];
  runs?: Record<string, unknown>;
  [key: string]: unknown;
};

export type PlanCollection = {
  plans: StrategyPlan[];
  cur: number;
  revision: number;
  [key: string]: unknown;
};

export type PlanStore = {
  load(): PlanCollection;
  save(state: PlanCollection): PlanCollection;
  createPlan(match?: MatchDetails): StrategyPlan;
  addPlan(state: PlanCollection, plan: StrategyPlan): PlanCollection;
  duplicatePlan(plan: StrategyPlan): StrategyPlan;
  importPlans(state: PlanCollection, imported: StrategyPlan[]): PlanCollection;
  getPlan(state: PlanCollection, id: string): StrategyPlan | null;
  selectPlan(state: PlanCollection, id: string): { state: PlanCollection; plan: StrategyPlan | null };
};

declare global {
  interface Window {
    PlanProofPlanStore?: {
      KEY: string;
      createStore(options?: { storage?: Storage }): PlanStore;
    };
  }
}

export const PLAN_STORAGE_KEY = "planproof-v2";

export function getPlanStore(): PlanStore {
  if (!window.PlanProofPlanStore) throw new Error("Plan storage is still loading. Refresh and try again.");
  return window.PlanProofPlanStore.createStore({ storage: window.localStorage });
}