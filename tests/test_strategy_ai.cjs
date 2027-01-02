const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const { applyGeneration } = require("../frontend/public/strategy-ai.js");
const PlanProofPlanStore = require("../frontend/public/plan-store.js");

const roles = "Top,Jungle,Mid,ADC,Support";
const listDefinitions = [
  ["Plays", ["Play name", "Owner:Team,Top,Jungle,Mid,ADC,Support", "Alternative play@Plays"]],
  ["Assumptions", ["Assumption", "Play it supports@Plays"]],
  ["Commitments", ["Commitment", "Supports play@Plays"]],
  ["Assignments", [`Role:${roles}`, "Responsibility", "Linked play@Plays"]],
];
const oneFields = ["Strategic intent", "How we gain and convert advantages"];

function plan() {
  return {
    one: { "Strategic intent": "Coach-authored intent" },
    ai: {},
    aiSource: {},
    q: [{ q: "Which lane?", a: "Bot" }],
    l: {
      Plays: [
        { id: "old-play", "Play name": "Bot pressure", Owner: "Team", status: "Unreviewed", generatedByAI: true },
        { id: "manual-play", "Play name": "Coach play", Owner: "Jungle", status: "Accepted" },
      ],
      Assumptions: [],
      Commitments: [],
      Assignments: [],
    },
  };
}

function output() {
  const items = [
    { key: "play-bot", list: "Plays", source: "proposal", quote: "", values: { "Play name": "Bot pressure", Owner: "Team", "Alternative play": "play-dragon" } },
    { key: "play-dragon", list: "Plays", source: "proposal", quote: "", values: { "Play name": "Dragon setup", Owner: "Jungle", "Alternative play": "" } },
    { key: "assumption-bot", list: "Assumptions", source: "proposal", quote: "", values: { Assumption: "Bot can create pressure", "Play it supports": "play-bot" } },
    { key: "dragon-commitment", list: "Commitments", source: "proposal", quote: "", values: { Commitment: "Prepare Dragon", "Supports play": "play-bot" } },
    ...roles.split(",").map((role, index) => ({
      key: `role-${index}`,
      list: "Assignments",
      source: "proposal",
      quote: "",
      values: { Role: role, Responsibility: `${role} responsibility`, "Linked play": "play-bot" },
    })),
  ];
  return {
    fields: [
      { name: "Strategic intent", value: "AI should not replace this", source: "proposal", quote: "" },
      { name: "How we gain and convert advantages", value: "Use bot pressure to open the map.", source: "proposal", quote: "" },
    ],
    items,
    questions: ["Which lane?", "What is the fallback?"],
  };
}

function apply(current, response = output(), selectedLists = listDefinitions.map(([name]) => name), requestedFields = oneFields) {
  let serial = 0;
  return applyGeneration(current, response, {
    oneFields: requestedFields,
    listDefinitions,
    selectedLists,
    makeId: () => `new-${++serial}`,
  });
}

test("generation resolves links, keeps coach content, asks only new questions and reuses IDs on repeat", () => {
  const original = plan();
  const generated = apply(original);
  const play = generated.l.Plays.find(item => item["Play name"] === "Bot pressure");
  assert.equal(play.id, "old-play");
  assert.equal(generated.one["Strategic intent"], "Coach-authored intent");
  assert.equal(generated.one["How we gain and convert advantages"], "Use bot pressure to open the map.");
  assert.equal(generated.l.Plays.filter(item => item["Play name"] === "Bot pressure").length, 1);
  assert.equal(generated.l.Plays.some(item => item.id === "manual-play"), true);
  assert.equal(generated.l.Assumptions[0]["Play it supports"], play.id);
  assert.equal(generated.l.Commitments[0]["Supports play"], play.id);
  assert.equal(play["Alternative play"], generated.l.Plays.find(item => item["Play name"] === "Dragon setup").id);
  assert.deepEqual(generated.l.Assignments.map(item => item.Role), roles.split(","));
  assert.ok(generated.l.Assignments.every(item => item["Linked play"] === play.id && item.status === "Unreviewed"));
  assert.deepEqual(generated.q, [
    { q: "Which lane?", a: "Bot" },
    { q: "What is the fallback?", a: "" },
  ]);

  const repeated = apply(generated);
  assert.equal(repeated.l.Plays.filter(item => item.generatedByAI && item["Play name"] === "Bot pressure").length, 1);
  assert.equal(repeated.l.Plays.find(item => item["Play name"] === "Bot pressure").id, play.id);
  assert.equal(repeated.l.Assignments.length, 5);
});

test("section regeneration keeps authored entries and replaces only unreviewed AI drafts", () => {
  const current = plan();
  const next = apply(current, {
    fields: [],
    items: [{ key: "fresh-play", list: "Plays", source: "proposal", quote: "", values: { "Play name": "New play", Owner: "Mid", "Alternative play": "" } }],
    questions: [],
  }, ["Plays"], []);
  assert.deepEqual(next.l.Plays.map(item => item.id), ["manual-play", "new-1"]);
  assert.equal(current.l.Plays.length, 2, "input remains unchanged if the caller needs rollback");
});

test("malformed or dangling generation throws without mutating the original plan", () => {
  const current = plan();
  const before = JSON.stringify(current);
  const malformed = output();
  malformed.items[2].values["Play it supports"] = "missing-play";
  assert.throws(() => apply(current, malformed), /unresolved or mismatched/);
  assert.equal(JSON.stringify(current), before);

  const incomplete = output();
  incomplete.items.pop();
  assert.throws(() => apply(current, incomplete), /exactly one assignment/);
  assert.equal(JSON.stringify(current), before);
});

function createWorkflow(fetchHandler) {
  const html = fs.readFileSync(require.resolve("../frontend/strategy-studio.html"), "utf8");
  const script = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)].map(match => match[1]).find(value => value.trim());
  assert.ok(script, "workflow inline script exists");
  const withoutInitialRender = script.replace(
    "draw();if(storeReadError)say(storeReadError);else if(!canSave)say('Saved plans could not be read, so changes will not be saved.');",
    "draw=()=>{};",
  );
  assert.notEqual(withoutInitialRender, script, "initial UI render is isolated from the request test");

  const requests = [];
  const messages = { textContent: "" };
  const context = vm.createContext({
    localStorage: { getItem: () => null, setItem: () => {} },
    location: { protocol: "http:", origin: "http://localhost:3000", search: "" },
    URLSearchParams,
    window: { addEventListener() {}, parent: {} },
    document: { getElementById: () => messages },
    fetch: async (url, options) => {
      requests.push({ url, options, payload: options?.body ? JSON.parse(options.body) : null });
      return fetchHandler(requests.at(-1));
    },
    StrategyAI: require("../frontend/public/strategy-ai.js"),
    PlanProofPlanStore,
  });
  vm.runInContext(`${withoutInitialRender}\nglobalThis.__aiTest = { runAI, fetchRiotMatch, blank, listDefinitions: LISTS, oneFields: AI_FIELDS, lists: AI_LISTS, setPlan: plan => { S = { plans: [plan], cur: 0 }; }, setRiotSession: (apiBase = '') => { S = { plans: [blank({ approved: { by: 'Coach', at: 1 }, runs: { 1: { ack: {}, data: null, reviews: {}, reflect: {}, meta: { fetchMatchId: 'NA1_123456', region: 'americas', apiBase } } } })], cur: 0 }; }, getPlan: () => P(), message: () => $('msg').textContent };`, context);
  return { hooks: context.__aiTest, requests };
}

test("Riot import preserves upstream diagnostics without blaming backend or key configuration", async () => {
  const { hooks } = createWorkflow(async () => ({
    ok: false,
    status: 502,
    json: async () => ({ detail: "Riot API connection reset after 3 attempts. Check outbound network access to Riot Match-V5." }),
  }));
  hooks.setRiotSession();
  await hooks.fetchRiotMatch();
  assert.match(hooks.message(), /Riot API connection reset after 3 attempts/);
  assert.doesNotMatch(hooks.message(), /Confirm the backend is running|RIOT_API_KEY is configured/);
});

test("Riot import reports backend reachability separately when fetch itself fails", async () => {
  const { hooks } = createWorkflow(async () => { throw new Error("Failed to fetch"); });
  hooks.setRiotSession();
  await hooks.fetchRiotMatch();
  assert.match(hooks.message(), /Could not reach PLAN\/\/PROOF backend/);
  assert.doesNotMatch(hooks.message(), /RIOT_API_KEY is configured/);
});

test("Riot import gives actionable guidance for a non-JSON backend 500", async () => {
  const { hooks } = createWorkflow(async () => ({
    ok: false,
    status: 500,
    json: async () => { throw new Error("Unexpected token < in JSON"); },
  }));
  hooks.setRiotSession();
  await hooks.fetchRiotMatch();
  assert.match(hooks.message(), /Backend returned a non-JSON response \(HTTP 500\)/);
  assert.match(hooks.message(), /backend terminal for an import diagnostic reference or server error/);
  assert.doesNotMatch(hooks.message(), /RIOT_API_KEY is configured/);
});

function createApprovalWorkflow() {
  const html = fs.readFileSync(require.resolve("../frontend/strategy-studio.html"), "utf8");
  const script = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)].map(match => match[1]).find(value => value.trim());
  const elements = new Map();
  class FakeText {
    constructor(value) { this.textContent = String(value); this.parentNode = null; }
  }
  class FakeElement {
    constructor(tag) {
      this.tagName = tag.toUpperCase();
      this.children = [];
      this.parentNode = null;
      this.classList = { toggle() {} };
      this._id = "";
    }
    set id(value) { this._id = value; elements.set(value, this); }
    get id() { return this._id; }
    get firstChild() { return this.children[0] || null; }
    get lastChild() { return this.children.at(-1) || null; }
    get textContent() { return this.children.map(child => child.textContent).join(""); }
    set textContent(value) { this.replaceChildren(new FakeText(value)); }
    append(...children) {
      for (const child of children) {
        const node = typeof child === "string" ? new FakeText(child) : child;
        if (node) { node.parentNode = this; this.children.push(node); }
      }
    }
    replaceChildren(...children) {
      this.children.forEach(child => { child.parentNode = null; });
      this.children = [];
      this.append(...children);
    }
    replaceWith(child) {
      if (!this.parentNode) return;
      const index = this.parentNode.children.indexOf(this);
      if (index >= 0) {
        const node = typeof child === "string" ? new FakeText(child) : child;
        node.parentNode = this.parentNode;
        this.parentNode.children[index] = node;
        this.parentNode = null;
      }
    }
  }
  for (const id of ["plans", "nav", "view", "msg"]) {
    const root = new FakeElement("div");
    root.id = id;
  }
  const documentElement = new FakeElement("html");
  const storage = new Map();
  const context = vm.createContext({
    localStorage: { getItem: key => storage.get(key) || null, setItem: (key, value) => storage.set(key, value) },
    location: { protocol: "http:", origin: "http://localhost:3000", search: "" },
    URLSearchParams,
    window: { addEventListener() {}, parent: {} },
    document: {
      createElement: tag => new FakeElement(tag),
      getElementById: id => elements.get(id) || null,
      documentElement,
      body: { classList: { add() {} } },
    },
    StrategyAI: require("../frontend/public/strategy-ai.js"),
    PlanProofPlanStore,
  });
  vm.runInContext(`${script}\nglobalThis.__approvalTest = { blank, setPlan: plan => { S = { plans: [plan], cur: 0 }; }, getPlan: () => P(), draw, refreshApproval, message: () => $('msg').textContent };`, context);
  return { hooks: context.__approvalTest, elements };
}

function findLabelControls(root, label) {
  const found = [];
  const pending = [root];
  while (pending.length) {
    const node = pending.pop();
    if (node?.tagName === "LABEL" && node.firstChild?.textContent === label) found.push(node.lastChild);
    if (node?.children) pending.push(...node.children);
  }
  return found;
}

function findLabelControl(root, label) {
  return findLabelControls(root, label)[0] || null;
}

function findButtons(root, text) {
  const found = [];
  const pending = [root];
  while (pending.length) {
    const node = pending.pop();
    if (node?.tagName === "BUTTON" && node.textContent === text) found.push(node);
    if (node?.children) pending.push(...node.children);
  }
  return found;
}

test("approval UI updates review, clarification, relationship and audit blockers as inputs change", () => {
  const { hooks, elements } = createApprovalWorkflow();
  const plan = hooks.blank({ brief: "Control bot river and prepare Dragon.", match: { Opponent: "Rivals" } });
  plan.ai["Strategic intent"] = "AI proposal";
  plan.q.push({ q: "Which lane has priority?", a: "" });
  plan.l.Plays.push({ id: "bot-play", status: "Unreviewed", generatedByAI: true, "Play name": "Bot pressure" });
  plan.l.Assumptions.push({ id: "linked-assumption", status: "Accepted", Assumption: "Bot can create pressure", "Play it supports": "missing-play" });
  plan.l.Assumptions.push({ id: "rejected-assumption", status: "Rejected", Assumption: "Unresolved: discarded detail" });
  plan.l.Commitments.push({
    id: "dragon-commitment", status: "Unreviewed", Commitment: "Prepare Dragon", Rule: "Custom (human review)",
    "Success criteria": "Coach confirms safe setup", "Failure criteria": "Unsafe setup is attempted",
  });
  hooks.setPlan(plan);
  hooks.draw();

  const button = elements.get("approve-button");
  const issues = elements.get("approval-issues");
  assert.equal(button.disabled, true);
  assert.match(issues.textContent, /2 item\(s\) still need Accepted or Rejected/);
  assert.match(issues.textContent, /AI-filled field/);
  assert.match(issues.textContent, /Answer or remove open questions/);
  assert.match(issues.textContent, /Repair the Play it supports relationship/);
  assert.doesNotMatch(issues.textContent, /Resolve fields marked Unresolved/);

  for (const decision of findButtons(elements.get("view"), "Accepted")) decision.onclick();
  assert.doesNotMatch(issues.textContent, /item\(s\) still need/);
  assert.equal(elements.get("approval-coverage").textContent, "Audit coverage: 0 of 1 accepted commitments can be automated, given the data.");

  const link = findLabelControls(elements.get("view"), "Play it supports").find(control => control.value === "missing-play");
  assert.ok(link);
  link.value = "bot-play";
  link.oninput();
  assert.doesNotMatch(issues.textContent, /Repair the Play it supports relationship/);
  assert.match(issues.textContent, /1 item\(s\) still need Accepted or Rejected/);
  const editedDecision = findButtons(elements.get("view"), "Accepted")[0];
  assert.ok(editedDecision, "editing an accepted linked item requires another review");
  editedDecision.onclick();

  const intent = findLabelControl(elements.get("view"), "Strategic intent");
  intent.value = "Coach-reviewed intent";
  intent.oninput();
  assert.doesNotMatch(issues.textContent, /AI-filled field/);
  const answer = findLabelControl(elements.get("view"), "Which lane has priority?");
  answer.value = "Bot lane";
  answer.oninput({ target: answer });
  assert.equal(button.disabled, false, issues.textContent);
  assert.match(elements.get("approval-summary").value, /Strategic intent: Coach-reviewed intent/);
});

test("approval click revalidates stale blockers and locks only after they are resolved", () => {
  const { hooks, elements } = createApprovalWorkflow();
  const plan = hooks.blank({ brief: "Play for bot pressure.", match: { Opponent: "Rivals" } });
  hooks.setPlan(plan);
  hooks.draw();

  const button = elements.get("approve-button");
  const coach = elements.get("approval-coach-name");
  coach.value = "Head Coach";
  assert.equal(button.disabled, false);
  plan.q.push({ q: "A newly added question", a: "" });
  button.onclick();
  assert.equal(plan.approved, null);
  assert.equal(button.disabled, true);
  assert.match(hooks.message(), /Resolve the listed blockers/);

  plan.q[0].a = "Resolved before approval";
  hooks.refreshApproval();
  assert.equal(button.disabled, false);
  button.onclick();
  assert.equal(plan.approved.by, "Head Coach");
  assert.match(elements.get("view").textContent, /Locked\. Approved by Head Coach/);
});

function workflowPlan(makeBlank) {
  const plan = makeBlank({ brief: "Control bot river and prepare Dragon." });
  plan.match.Opponent = "Opponent";
  plan.l.Plays.push({ id: "existing-play", status: "Accepted", "Play name": "Bot pressure" });
  plan.l.Plays.push({ id: "replaceable-ai-play", status: "Unreviewed", generatedByAI: true, "Play name": "Old AI play" });
  plan.l.Assumptions.push({ id: "rejected-assumption", status: "Rejected", Assumption: "Discarded" });
  plan.l.Assumptions.push({ id: "retained-ai-assumption", status: "Unreviewed", generatedByAI: true, Assumption: "Retained outside selected section" });
  plan.q.push({ q: "Which lane has priority?", a: "Bot" });
  return plan;
}

function jsonResponse(body) {
  return { ok: true, json: async () => body };
}

function generationResponse(hooks, selectedLists = hooks.lists, requestedFields = hooks.oneFields) {
  const counts = { Plays: 3, Assumptions: 3, Commitments: 4, Assignments: 5 };
  const keys = new Map(selectedLists.map(list => [list, Array.from({ length: counts[list] }, (_, index) => `${list.toLowerCase()}-${index + 1}`)]));
  const roles = ["Top", "Jungle", "Mid", "ADC", "Support"];
  const items = selectedLists.flatMap(list => Array.from({ length: counts[list] }, (_, index) => {
    const values = {};
    for (const spec of hooks.listDefinitions.find(([name]) => name === list)[1]) {
      const [label, options] = spec.split(":");
      const [name, targetList] = label.split("@");
      if (targetList) {
        const targets = keys.get(targetList) || [];
        const target = targets[Math.min(index === 0 && targetList === list ? 1 : index, targets.length - 1)];
        values[name] = target || "";
      } else if (name === "Play name") {
        values[name] = index === 0 ? "Bot pressure" : `AI play ${index + 1}`;
      } else if (name === "Role") {
        values[name] = roles[index];
      } else if (name === "Rule") {
        values[name] = "Custom (human review)";
      } else if (options) {
        values[name] = options.split(",")[0];
      } else {
        values[name] = `${name} proposal ${index + 1}`;
      }
    }
    return { key: keys.get(list)[index], list, source: "proposal", quote: "", values };
  }));
  return {
    fields: requestedFields.map(name => ({ name, value: `${name} proposal`, source: "proposal", quote: "" })),
    items,
    questions: [],
  };
}

function healthResponse(...contracts) {
  const body = { status: "ok" };
  if (!contracts.length) body.strategy_ai_generation_contract = "strategy-ai-v1";
  else if (contracts[0] !== undefined) body.strategy_ai_generation_contract = contracts[0];
  return jsonResponse(body);
}

test("runAI sends the complete generation request and existing item references", async () => {
  const { hooks, requests } = createWorkflow(request => request.url.includes("/api/health")
    ? healthResponse()
    : jsonResponse(generationResponse(hooks)));
  const plan = workflowPlan(hooks.blank);
  hooks.setPlan(plan);

  await hooks.runAI(false);

  assert.equal(requests.length, 2);
  assert.match(requests[0].url, /\/api\/health\?/);
  assert.equal(requests[0].options.cache, "no-store");
  assert.equal(requests[0].payload, null);
  assert.equal(requests[1].url, "http://localhost:3000/api/ai/strategy");
  assert.equal(requests[1].payload.mode, "organize");
  assert.deepEqual(Array.from(requests[1].payload.one_fields), ["Strategic intent", "How we gain and convert advantages"]);
  assert.deepEqual(Array.from(requests[1].payload.generate_lists), ["Plays", "Assumptions", "Commitments", "Assignments"]);
  assert.deepEqual(JSON.parse(JSON.stringify(requests[1].payload.existing_items)), [
    { id: "existing-play", list: "Plays", status: "Accepted", title: "Bot pressure" },
  ]);
  assert.deepEqual(JSON.parse(JSON.stringify(requests[1].payload.clarifications)), [
    { question: "Which lane has priority?", answer: "Bot" },
  ]);
  assert.equal(plan.l.Plays.filter(item => item["Play name"] === "Bot pressure").length, 1);
  assert.equal(plan.l.Assignments.filter(item => item.status === "Unreviewed").length, 5);
  assert.ok(plan.aiGeneration);
  assert.match(hooks.message(), /Strategy draft generated/);
});

test("runAI sends a gap-review request with no generation fields or lists", async () => {
  const { hooks, requests } = createWorkflow(() => jsonResponse({ questions: ["Who tracks Dragon timer?"] }));
  const plan = workflowPlan(hooks.blank);
  hooks.setPlan(plan);

  await hooks.runAI(true);

  assert.equal(requests.length, 1);
  assert.equal(requests[0].payload.mode, "review");
  assert.deepEqual(Array.from(requests[0].payload.one_fields), []);
  assert.deepEqual(Array.from(requests[0].payload.generate_lists), []);
  assert.deepEqual(JSON.parse(JSON.stringify(plan.q.at(-1))), { q: "Who tracks Dragon timer?", a: "" });
  assert.match(hooks.message(), /Gap check complete/);
});

test("runAI sends only the selected section during regeneration", async () => {
  const { hooks, requests } = createWorkflow(request => request.url.includes("/api/health")
    ? healthResponse()
    : jsonResponse(generationResponse(hooks, ["Plays"], [])));
  hooks.setPlan(workflowPlan(hooks.blank));

  await hooks.runAI(false, { fields: [], lists: ["Plays"] });

  assert.equal(requests.length, 2);
  assert.equal(requests[1].payload.mode, "organize");
  assert.deepEqual(Array.from(requests[1].payload.one_fields), []);
  assert.deepEqual(Array.from(requests[1].payload.generate_lists), ["Plays"]);
  assert.deepEqual(JSON.parse(JSON.stringify(requests[1].payload.existing_items)), [
    { id: "existing-play", list: "Plays", status: "Accepted", title: "Bot pressure" },
    { id: "retained-ai-assumption", list: "Assumptions", status: "Unreviewed", title: "Retained outside selected section" },
  ]);
  assert.equal(hooks.getPlan().l.Plays.filter(item => item["Play name"] === "Bot pressure").length, 1);
  assert.match(hooks.message(), /Strategy draft generated/);
});

test("runAI stops before generation when the backend contract is missing or outdated", async () => {
  for (const contract of [undefined, "strategy-ai-v0"]) {
    const { hooks, requests } = createWorkflow(() => healthResponse(contract));
    const plan = workflowPlan(hooks.blank);
    hooks.setPlan(plan);
    const before = JSON.stringify(plan);

    await hooks.runAI(false);

    assert.equal(requests.length, 1);
    assert.match(requests[0].url, /\/api\/health\?/);
    assert.equal(JSON.stringify(hooks.getPlan()), before);
    assert.match(hooks.message(), /backend is outdated/i);
    assert.match(hooks.message(), /\.\/run\.sh/);
    assert.match(hooks.message(), /existing plan was not changed/);
  }
});

test("runAI reports an unreachable backend health endpoint without changing the plan", async () => {
  const { hooks, requests } = createWorkflow(() => { throw new Error("connection refused"); });
  const plan = workflowPlan(hooks.blank);
  hooks.setPlan(plan);
  const before = JSON.stringify(plan);

  await hooks.runAI(false);

  assert.equal(requests.length, 1);
  assert.equal(JSON.stringify(hooks.getPlan()), before);
  assert.match(hooks.message(), /Could not reach the backend health endpoint/);
  assert.match(hooks.message(), /existing plan was not changed/);
});