const assert = require("node:assert/strict");
const test = require("node:test");
const { createStore, blankPlan } = require("../frontend/public/plan-store.js");

function memoryStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem: key => values.has(key) ? values.get(key) : null,
    setItem: (key, value) => values.set(key, value),
    values,
  };
}

function fixture() {
  let nextId = 0;
  const storage = memoryStorage();
  const store = createStore({ storage, idFactory: () => `generated-${++nextId}` });
  return { storage, store };
}

test("v1 browser plans migrate once and keep their match context", () => {
  const storage = memoryStorage({
    "planproof-v1": JSON.stringify({ plans: [{ opponent: "Blue Fox", team: "North", game: "2", side: "Red", brief: "Play for bot" }] }),
  });
  let nextId = 0;
  const store = createStore({ storage, idFactory: () => `migration-${++nextId}` });
  const migrated = store.load();
  assert.equal(migrated.plans.length, 1);
  assert.equal(migrated.plans[0].id, "migration-1");
  assert.equal(migrated.plans[0].match.Opponent, "Blue Fox");
  assert.equal(migrated.plans[0].match["Our team"], "North");
  assert.equal(migrated.plans[0].match.Game, "2");
  assert.equal(migrated.plans[0].brief, "Play for bot");
  assert.ok(storage.getItem("planproof-v2"));
  assert.equal(store.load().plans[0].id, "migration-1", "a later load must not change the assigned plan ID");
});

test("existing plans without IDs receive unique stable IDs without losing content", () => {
  const first = blankPlan({ match: { Opponent: "One" } });
  const second = { ...blankPlan({ match: { Opponent: "Two" } }), id: first.id };
  const storage = memoryStorage({ "planproof-v2": JSON.stringify({ plans: [first, second], cur: 0 }) });
  let nextId = 0;
  const store = createStore({ storage, idFactory: () => `dedup-${++nextId}` });
  const loaded = store.load();
  assert.equal(new Set(loaded.plans.map(plan => plan.id)).size, 2);
  assert.equal(loaded.plans[0].id, first.id);
  assert.equal(loaded.plans[1].match.Opponent, "Two");
  assert.equal(store.load().plans[1].id, loaded.plans[1].id);
});

test("creating and copying plans assigns distinct IDs and leaves source plan unchanged", () => {
  const { store } = fixture();
  const state = store.load();
  const plan = store.createPlan({ Opponent: "Harbor" });
  plan.l.Plays.push({ id: "play-a", "Play name": "Bot pressure" });
  plan.approved = { by: "Coach" };
  const withPlan = store.addPlan(state, plan);
  const copy = store.duplicatePlan(plan);
  assert.notEqual(copy.id, plan.id);
  assert.deepEqual(copy.l.Plays, plan.l.Plays);
  assert.deepEqual(plan.approved, { by: "Coach" }, "copy creation must not mutate the source");
  const withCopy = store.addPlan(withPlan, copy);
  assert.equal(new Set(withCopy.plans.map(item => item.id)).size, 2);
  assert.equal(withCopy.cur, 1);
});

test("restoring a backup keeps existing content and rekeys colliding or repeated plan IDs", () => {
  const { store } = fixture();
  const existing = store.createPlan({ Opponent: "Existing" });
  const state = store.addPlan(store.load(), existing);
  const before = JSON.stringify(existing);
  const backup = [
    { ...blankPlan({ match: { Opponent: "Restored collision" } }), id: existing.id },
    { ...blankPlan({ match: { Opponent: "Restored duplicate" } }), id: "backup-id" },
    { ...blankPlan({ match: { Opponent: "Restored duplicate again" } }), id: "backup-id" },
  ];
  const restored = store.importPlans(state, backup);
  assert.equal(restored.plans[0].id, existing.id);
  assert.equal(restored.plans[0].match.Opponent, "Existing");
  assert.equal(JSON.stringify(existing), before);
  assert.equal(new Set(restored.plans.map(plan => plan.id)).size, 4);
  assert.deepEqual(restored.plans.slice(1).map(plan => plan.match.Opponent), ["Restored collision", "Restored duplicate", "Restored duplicate again"]);
});

test("unknown plan IDs resolve to no plan and never create a fallback", () => {
  const { store } = fixture();
  const first = store.createPlan({ Opponent: "Saved one" });
  const second = store.createPlan({ Opponent: "Saved two" });
  const state = store.addPlan(store.addPlan(store.load(), first), second);
  const selected = store.selectPlan(state, second.id);
  assert.equal(selected.plan.id, second.id);
  assert.equal(selected.state.cur, 1);
  const missing = store.selectPlan(state, "missing-plan");
  assert.equal(missing.plan, null);
  assert.equal(missing.state.cur, state.cur, "unknown IDs must not fall back to the last active plan");
  assert.equal(missing.state.plans.length, 2);
});

test("stale tabs cannot overwrite a newer collection snapshot", () => {
  const storage = memoryStorage();
  const firstTab = createStore({ storage, idFactory: () => "new-plan" });
  const secondTab = createStore({ storage, idFactory: () => "stale-plan" });
  const firstSnapshot = firstTab.load();
  const staleSnapshot = secondTab.load();
  firstTab.save(firstTab.addPlan(firstSnapshot, firstTab.createPlan({ Opponent: "Newest" })));
  assert.throws(() => secondTab.save(secondTab.addPlan(staleSnapshot, secondTab.createPlan({ Opponent: "Stale" }))), error => error.name === "PlanStoreConflictError");
  assert.equal(JSON.parse(storage.getItem("planproof-v2")).plans[0].match.Opponent, "Newest");
});

test("malformed saved data and invalid backups are rejected without replacing the stored state", () => {
  const storage = memoryStorage({ "planproof-v2": "not-json" });
  const store = createStore({ storage });
  assert.throws(() => store.load(), /could not be read/);
  assert.throws(() => store.importPlans({ plans: [], cur: 0, revision: 0 }, [{ id: "bad" }]), /not a PLAN\/\/PROOF plan backup/);
  assert.equal(storage.getItem("planproof-v2"), "not-json");
});