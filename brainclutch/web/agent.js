function element(tag, text, className) {
  const value = document.createElement(tag);
  if (className) value.className = className;
  if (text !== undefined) value.textContent = text;
  return value;
}

function formatStatus(value) {
  return String(value || "unknown").replaceAll("_", " ");
}

function renderRuns(data) {
  const root = document.querySelector("#agent-runs");
  root.replaceChildren();
  if (!data.runs.length) {
    root.append(element("div", "No local research runs yet.", "empty"));
    document.querySelector("#status").textContent = "Agent ready · no runs yet";
    return;
  }
  data.runs.forEach((run, index) => {
    const button = element("button", undefined, "agent-run-button");
    button.type = "button";
    const top = element("div");
    top.append(element("span", formatStatus(run.status), `run-status ${run.status}`), element("time", new Date(run.started_at).toLocaleDateString()));
    button.append(top, element("strong", run.question), element("small", `${run.step_count} / ${run.max_steps} retrieval steps`));
    button.addEventListener("click", () => loadRun(run.id, button));
    root.append(button);
    if (index === 0) loadRun(run.id, button);
  });
  document.querySelector("#status").textContent = `${data.runs.length} local research run${data.runs.length === 1 ? "" : "s"}`;
}

function renderAnswer(data) {
  const root = document.querySelector("#agent-detail");
  root.replaceChildren();
  const header = element("header", undefined, "agent-answer-header");
  const state = element("div");
  state.append(element("span", formatStatus(data.status), `run-status ${data.status}`), element("span", `${data.step_count} retrieval steps`, "agent-step-count"));
  header.append(state, element("h2", data.question));
  root.append(header);

  const answer = element("article", undefined, "agent-answer");
  answer.append(element("span", "Evidence-backed answer", "kicker"), element("p", data.answer || "No supported answer was produced."));
  if (data.uncertainty) {
    const uncertainty = element("div", undefined, "agent-uncertainty");
    uncertainty.append(element("strong", "Uncertainty"), element("p", data.uncertainty));
    answer.append(uncertainty);
  }
  root.append(answer);

  const contradictions = data.answer_json?.contradictions || [];
  if (contradictions.length) {
    const block = element("section", undefined, "agent-contradictions");
    block.append(element("span", "Contradictions", "kicker"));
    contradictions.forEach((item) => block.append(element("p", item)));
    root.append(block);
  }

  const citations = element("section", undefined, "agent-citations");
  citations.append(element("div", undefined, "agent-section-title"));
  citations.firstChild.append(element("span", "Local citations", "kicker"), element("h3", `${data.citations.length} supporting observation${data.citations.length === 1 ? "" : "s"}`));
  const evidence = new Map(data.citation_evidence.map((item) => [item.id, item]));
  data.citations.forEach((citation, index) => {
    const item = evidence.get(citation.observation_id);
    const card = element("article", undefined, "agent-citation");
    card.append(element("span", `[${index + 1}] ${citation.observation_id}`, "agent-citation-id"), element("strong", citation.claim));
    if (item) card.append(element("p", item.text), element("small", `${item.owner_scope} · ${item.connector_id} · ${item.source_uri}`));
    citations.append(card);
  });
  if (!data.citations.length) citations.append(element("div", "The result was unknown, so no unsupported citation was invented.", "empty"));
  root.append(citations);

  const steps = element("section", undefined, "agent-steps");
  const stepTitle = element("div", undefined, "agent-section-title");
  stepTitle.append(element("span", "Retrieval trace", "kicker"), element("h3", "How the answer was assembled"));
  steps.append(stepTitle);
  data.steps.forEach((step) => {
    const row = element("article", undefined, "agent-step");
    row.append(element("span", String(step.step_number).padStart(2, "0"), "agent-step-number"));
    const detail = element("div");
    detail.append(element("strong", step.tool_name.replaceAll("_", " ")), element("p", step.input_summary), element("small", step.result_summary));
    row.append(detail);
    steps.append(row);
  });
  root.append(steps);
}

function loadRun(runId, button) {
  document.querySelectorAll(".agent-run-button").forEach((item) => item.classList.toggle("active", item === button));
  fetch(`/api/v1/agent/run?run_id=${encodeURIComponent(runId)}`, { cache: "no-store" })
    .then((response) => { if (!response.ok) throw new Error("Run unavailable"); return response.json(); })
    .then(renderAnswer)
    .catch(() => { document.querySelector("#agent-detail").replaceChildren(element("div", "Could not read this local run.", "empty")); });
}

fetch("/api/v1/agent/runs", { cache: "no-store" })
  .then((response) => { if (!response.ok) throw new Error("History unavailable"); return response.json(); })
  .then(renderRuns)
  .catch(() => { document.querySelector("#status").textContent = "Agent history unavailable"; });

fetch("/api/v1/ai/status", { cache: "no-store" })
  .then((response) => response.json())
  .then((data) => {
    const model = data.generation_model || "No generation model configured";
    document.querySelector("#agent-model-state").textContent = `${data.provider} · ${model} · ${data.available ? "server online" : "server offline"}`;
  })
  .catch(() => { document.querySelector("#agent-model-state").textContent = "Local model status unavailable"; });
