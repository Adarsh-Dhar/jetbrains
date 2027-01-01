(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.StrategyAI = factory();
})(globalThis, function () {
  const normalize = value => String(value || "").trim().toLocaleLowerCase();
  const titleField = values => ["Commitment", "Play name", "Assumption", "Role"].find(name => values[name] != null);
  const clone = value => JSON.parse(JSON.stringify(value));

  function applyGeneration(plan, data, { oneFields, listDefinitions, selectedLists = listDefinitions.map(([name]) => name), makeId }) {
    if (!data || !Array.isArray(data.fields) || !Array.isArray(data.items) || !Array.isArray(data.questions)) {
      throw new Error("AI returned an incomplete strategy response.");
    }
    const next = clone(plan);
    next.ai ||= {};
    next.aiSource ||= {};
    next.q ||= [];
    const definitions = new Map(listDefinitions.map(([name, fields]) => [name, fields]));
    const selected = new Set(selectedLists);
    const allowedFields = new Set(oneFields);
    const fieldNames = new Set();
    for (const field of data.fields) {
      if (!field || !allowedFields.has(field.name) || fieldNames.has(field.name) || typeof field.value !== "string" || !field.value.trim()) {
        throw new Error("AI returned an invalid or duplicate strategy field.");
      }
      fieldNames.add(field.name);
    }
    if (fieldNames.size !== allowedFields.size) throw new Error("AI did not populate every requested strategy field.");

    const idsByKey = new Map();
    const listByKey = new Map();
    const existingIds = new Map();
    for (const [listName] of listDefinitions) {
      for (const item of next.l[listName] || []) {
        if (item.id && item.status !== "Rejected") existingIds.set(item.id, listName);
      }
    }

    const seenKeys = new Set();
    const seenTitles = new Set();
    const staged = [];
    for (const draft of data.items) {
      const fields = definitions.get(draft?.list);
      if (!selected.has(draft?.list) || !fields || !draft.key || seenKeys.has(draft.key) || !draft.values || typeof draft.values !== "object") {
        throw new Error("AI returned an invalid or duplicate strategy item.");
      }
      const names = fields.map(field => field.split(":", 1)[0].split("@", 1)[0]);
      if (Object.keys(draft.values).length !== names.length || names.some(name => typeof draft.values[name] !== "string")) {
        throw new Error("AI did not fill every field in a strategy item.");
      }
      const optionFields = new Map(fields.map(field => {
        const [label, optionText] = field.split(":");
        const [name, link] = label.split("@");
        return [name, { link: link || null, options: optionText ? optionText.split(",") : null }];
      }));
      for (const [name, { link, options }] of optionFields) {
        const value = draft.values[name].trim();
        if (options && value && !options.includes(value)) throw new Error("AI returned an unsupported option for " + name + ".");
        if (!link && !value) throw new Error("AI left " + name + " empty.");
      }
      const mainTitle = titleField(draft.values);
      if (!mainTitle || !draft.values[mainTitle].trim()) throw new Error("AI returned a strategy item without a name or role.");
      const titleKey = draft.list + "\u0000" + normalize(draft.values[mainTitle]);
      if (seenTitles.has(titleKey)) throw new Error("AI returned duplicate strategy items.");
      seenTitles.add(titleKey);
      seenKeys.add(draft.key);

      const target = next.l[draft.list] || (next.l[draft.list] = []);
      const oldDraft = target.find(item => item.generatedByAI && item.status === "Unreviewed" && normalize(item[mainTitle]) === normalize(draft.values[mainTitle]));
      const currentMatch = target.find(item => item.status !== "Rejected" && !item.generatedByAI && normalize(item[mainTitle]) === normalize(draft.values[mainTitle]));
      const acceptedMatch = target.find(item => item.status !== "Rejected" && item.generatedByAI && item.status !== "Unreviewed" && normalize(item[mainTitle]) === normalize(draft.values[mainTitle]));
      const retained = currentMatch || acceptedMatch;
      const id = retained?.id || oldDraft?.id || makeId();
      if (!retained) {
        const values = { ...draft.values };
        const item = {
          ...values,
          id,
          status: "Unreviewed",
          generatedByAI: true,
          source: ["brief", "clarification", "proposal"].includes(draft.source) ? draft.source : "proposal",
          quote: typeof draft.quote === "string" ? draft.quote : "",
        };
        item.unresolved = Object.entries(values).filter(([, value]) => /^\s*Unresolved\b/i.test(value)).map(([name]) => name);
        staged.push({ list: draft.list, item, values, fields });
      }
      idsByKey.set(draft.key, id);
      listByKey.set(draft.key, draft.list);
    }
    for (const name of selected) {
      if (!data.items.some(item => item.list === name)) throw new Error("AI did not generate content for " + name + ".");
    }
    if (selected.has("Assignments")) {
      const assignments = data.items.filter(item => item.list === "Assignments");
      const assignmentRoles = assignments.map(item => item.values.Role);
      if (assignments.length !== 5 || new Set(assignmentRoles).size !== 5 || rolesMissing(assignmentRoles)) {
        throw new Error("AI must create exactly one assignment for each player role.");
      }
    }

    for (const list of selected) {
      next.l[list] = (next.l[list] || []).filter(item => !item.generatedByAI || item.status !== "Unreviewed");
    }
    for (const { list, item } of staged) next.l[list].push(item);

    for (const { list, item, values, fields } of staged) {
      for (const field of fields) {
        const label = field.split(":", 1)[0];
        const [name, targetList] = label.split("@");
        if (!targetList) continue;
        const reference = values[name];
        if (!reference) continue;
        const targetId = idsByKey.has(reference) ? idsByKey.get(reference) : reference;
        const resolvedList = idsByKey.has(reference) ? listByKey.get(reference) : existingIds.get(reference);
        if (resolvedList !== targetList || !next.l[targetList]?.some(target => target.id === targetId && target.status !== "Rejected")) {
          throw new Error("AI returned an unresolved or mismatched strategy relationship.");
        }
        item[name] = targetId;
      }
    }

    for (const field of data.fields) {
      if (!next.one[field.name] || Object.prototype.hasOwnProperty.call(next.ai, field.name)) {
        next.one[field.name] = field.value.trim();
        next.ai[field.name] = field.quote || "";
        next.aiSource[field.name] = ["brief", "clarification", "proposal"].includes(field.source) ? field.source : "proposal";
      }
    }

    const existingQuestions = new Set(next.q.map(question => normalize(question.q)));
    for (const question of data.questions) {
      if (typeof question !== "string" || !question.trim()) throw new Error("AI returned an invalid clarification question.");
      const key = normalize(question);
      if (!existingQuestions.has(key)) {
        next.q.push({ q: question.trim(), a: "" });
        existingQuestions.add(key);
      }
    }
    const counts = Object.fromEntries(listDefinitions.map(([name]) => [name, (next.l[name] || []).filter(item => item.generatedByAI && item.status !== "Rejected").length]));
    next.aiGeneration = { at: Date.now(), counts };
    return next;
  }

  function rolesMissing(roles) {
    return ["Top", "Jungle", "Mid", "ADC", "Support"].some(role => !roles.includes(role));
  }

  return { applyGeneration };
});