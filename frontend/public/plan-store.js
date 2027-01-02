(function (root, factory) {
  const store = factory();
  if (typeof module === "object" && module.exports) module.exports = store;
  if (root) root.PlanProofPlanStore = store;
})(typeof globalThis === "undefined" ? this : globalThis, function () {
  const KEY = "planproof-v2";
  const LEGACY_KEY = "planproof-v1";
  const LISTS = [
    "Player profiles", "Scouting observations", "Matchups", "Routes", "Plays", "Assumptions",
    "Fight playbooks", "Policies", "Commitments", "Assignments", "Practice scenarios",
  ];

  function makeId() {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
    return `plan-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  }

  function blankPlan(overrides = {}) {
    const { match = {}, ...rest } = overrides;
    return {
      id: makeId(),
      match: { Game: "1", Side: "Blue", ...match },
      brief: "",
      one: {},
      ai: {},
      aiSource: {},
      l: Object.fromEntries(LISTS.map((name) => [name, []])),
      q: [],
      version: 1,
      approved: null,
      history: [],
      ...rest,
    };
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function createStore({ storage = globalThis.localStorage, key = KEY, legacyKey = LEGACY_KEY, blank = blankPlan, idFactory = makeId } = {}) {
    if (!storage) throw new Error("Browser local storage is unavailable.");

    function validPlan(plan) {
      return !!plan && typeof plan === "object" && plan.match && typeof plan.match === "object"
        && plan.one && typeof plan.one === "object" && plan.l && typeof plan.l === "object";
    }

    function normalizePlan(plan, usedIds) {
      if (!validPlan(plan)) throw new Error("Saved data contains an invalid plan.");
      const normalized = { ...blank(), ...plan, match: { ...(plan.match || {}) }, one: { ...(plan.one || {}) }, l: { ...(plan.l || {}) } };
      let id = typeof plan.id === "string" && plan.id.trim() ? plan.id.trim() : "";
      if (!id || usedIds.has(id)) {
        do { id = idFactory(); } while (!id || usedIds.has(id));
      }
      normalized.id = id;
      usedIds.add(id);
      return normalized;
    }

    function parse(raw, label) {
      try { return JSON.parse(raw); }
      catch { throw new Error(`${label} could not be read as plan data.`); }
    }

    function load() {
      const raw = storage.getItem(key);
      let state;
      let changed = false;
      if (raw !== null) {
        const parsed = parse(raw, "Saved plans");
        if (!parsed || !Array.isArray(parsed.plans)) throw new Error("Saved plans are not in a supported format.");
        const usedIds = new Set();
        const plans = parsed.plans.map((plan) => {
          if (!plan?.id || usedIds.has(plan.id)) changed = true;
          return normalizePlan(plan, usedIds);
        });
        const cur = Number.isInteger(parsed.cur) && parsed.cur >= 0 && parsed.cur < plans.length ? parsed.cur : 0;
        if (cur !== parsed.cur) changed = true;
        state = { ...parsed, plans, cur, revision: Number.isSafeInteger(parsed.revision) && parsed.revision >= 0 ? parsed.revision : 0 };
        if (!Number.isSafeInteger(parsed.revision) || parsed.revision < 0) changed = true;
      } else {
        const oldRaw = storage.getItem(legacyKey);
        if (oldRaw !== null) {
          const legacy = parse(oldRaw, "Legacy plans");
          if (!legacy || !Array.isArray(legacy.plans)) throw new Error("Legacy plans are not in a supported format.");
          const usedIds = new Set();
          const plans = legacy.plans.map((item) => {
            const migrated = blank({
              brief: item.brief || "",
              match: { Opponent: item.opponent, "Our team": item.team, Game: item.game || "1", Side: item.side || "Blue" },
            });
            delete migrated.id;
            return normalizePlan(migrated, usedIds);
          });
          state = { plans, cur: 0, revision: 0 };
          changed = true;
        } else {
          state = { plans: [], cur: 0, revision: 0 };
        }
      }

      if (changed) {
        state.revision += 1;
        storage.setItem(key, JSON.stringify(state));
      }
      return state;
    }

    function save(state) {
      if (!state || !Array.isArray(state.plans)) throw new Error("Cannot save invalid plan data.");
      const currentRaw = storage.getItem(key);
      const current = currentRaw === null ? { revision: 0 } : parse(currentRaw, "Saved plans");
      const currentRevision = Number.isSafeInteger(current.revision) && current.revision >= 0 ? current.revision : 0;
      const expectedRevision = Number.isSafeInteger(state.revision) && state.revision >= 0 ? state.revision : 0;
      if (currentRevision !== expectedRevision) {
        const error = new Error("Plans changed in another tab. Reload this page before saving to avoid overwriting newer edits.");
        error.name = "PlanStoreConflictError";
        throw error;
      }
      const nextRevision = currentRevision + 1;
      storage.setItem(key, JSON.stringify({ ...state, revision: nextRevision }));
      state.revision = nextRevision;
      return state;
    }

    function createPlan(match = {}) {
      const plan = blank({ match });
      const id = idFactory();
      return { ...plan, id };
    }

    function addPlan(state, plan) {
      if (!validPlan(plan)) throw new Error("Cannot add an invalid plan.");
      const usedIds = new Set(state.plans.map((item) => item.id).filter(Boolean));
      const normalized = normalizePlan(plan, usedIds);
      const plans = [...state.plans, normalized];
      return { ...state, plans, cur: plans.length - 1 };
    }

    function duplicatePlan(plan) {
      if (!validPlan(plan)) throw new Error("Cannot copy an invalid plan.");
      return { ...clone(plan), id: idFactory() };
    }

    function importPlans(state, imported) {
      if (!Array.isArray(imported) || !imported.every(validPlan)) throw new Error("That file is not a PLAN//PROOF plan backup.");
      const usedIds = new Set(state.plans.map((plan) => plan.id).filter(Boolean));
      const additions = imported.map((plan) => normalizePlan(plan, usedIds));
      return { ...state, plans: [...state.plans, ...additions], cur: additions.length ? state.plans.length + additions.length - 1 : state.cur };
    }

    function getPlan(state, id) {
      return state.plans.find((plan) => plan.id === id) || null;
    }

    function selectPlan(state, id) {
      const index = state.plans.findIndex((plan) => plan.id === id);
      return index < 0 ? { state, plan: null } : { state: { ...state, cur: index }, plan: state.plans[index] };
    }

    return { load, save, createPlan, addPlan, duplicatePlan, importPlans, getPlan, selectPlan };
  }

  return { KEY, LEGACY_KEY, LISTS, makeId, blankPlan, createStore };
});