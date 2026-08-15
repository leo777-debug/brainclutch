const form = document.querySelector("#search-form");
const resultsRoot = document.querySelector("#results");
const resultCount = document.querySelector("#result-count");
const resultTitle = document.querySelector("#result-title");
const previousPage = document.querySelector("#previous-page");
const nextPage = document.querySelector("#next-page");
const pageStatus = document.querySelector("#page-status");
const evidencePanel = document.querySelector("#evidence-panel");
const evidenceContent = document.querySelector("#evidence-content");
const pageSize = 20;
let offset = 0;
let total = 0;

function label(value) {
  return String(value || "unknown").replaceAll("_", " ");
}

function addText(parent, tag, text, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  parent.append(element);
  return element;
}

function formatDate(value) {
  if (!value) return "Unknown date";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function currentParameters() {
  const parameters = new URLSearchParams();
  const data = new FormData(form);
  for (const [key, rawValue] of data.entries()) {
    const value = String(rawValue).trim();
    if (value && !(key === "confidence" && value === "0")) parameters.append(key, value);
  }
  parameters.set("limit", pageSize);
  parameters.set("offset", offset);
  return parameters;
}

function updateFilterCount() {
  const data = new FormData(form);
  let count = 0;
  for (const [key, rawValue] of data.entries()) {
    const value = String(rawValue).trim();
    if (key !== "q" && key !== "mode" && value && !(key === "confidence" && value === "0")) count += 1;
  }
  document.querySelector("#active-filter-count").textContent = `${count} active`;
}

function renderResult(result) {
  const article = document.createElement("article");
  article.className = "search-result";
  const top = document.createElement("div");
  top.className = "result-topline";
  addText(top, "span", label(result.memory_type), "result-type");
  addText(top, "span", label(result.claim_status), `result-status status-${result.claim_status}`);
  addText(top, "time", formatDate(result.occurred_at), "result-date");
  article.append(top);

  addText(article, "h3", result.title || result.snippet || "Untitled memory");
  if (result.title && result.snippet) addText(article, "p", result.snippet, "result-snippet");

  const meta = document.createElement("div");
  meta.className = "result-meta";
  if (result.connector_id) addText(meta, "span", result.connector_id);
  if (result.source_type) addText(meta, "span", result.source_type);
  addText(meta, "span", `${Math.round(Number(result.confidence) * 100)}% confidence`);
  addText(meta, "span", label(result.owner_scope));
  article.append(meta);

  if (result.source_record_id) {
    const evidence = document.createElement("button");
    evidence.type = "button";
    evidence.className = "evidence-button";
    evidence.textContent = "Inspect evidence";
    evidence.addEventListener("click", () => showEvidence(result.source_record_id));
    article.append(evidence);
  }
  return article;
}

function renderResults(data) {
  total = data.total;
  resultsRoot.replaceChildren();
  resultsRoot.setAttribute("aria-busy", "false");
  resultTitle.textContent = data.query ? `Results for “${data.query}”` : "Browse memory";
  resultCount.textContent = `${total.toLocaleString()} ${total === 1 ? "result" : "results"}`;
  if (!data.results.length) {
    addText(resultsRoot, "div", "No evidence matched. Broaden the filters or try different words.", "search-empty");
  } else {
    data.results.forEach((result) => resultsRoot.append(renderResult(result)));
  }
  const page = total ? Math.floor(offset / pageSize) + 1 : 0;
  const pages = total ? Math.ceil(total / pageSize) : 0;
  pageStatus.textContent = `Page ${page} of ${pages}`;
  previousPage.disabled = offset === 0;
  nextPage.disabled = offset + pageSize >= total;
}

async function runSearch() {
  updateFilterCount();
  resultsRoot.setAttribute("aria-busy", "true");
  resultCount.textContent = "Searching local index…";
  try {
    const response = await fetch(`/api/v1/search?${currentParameters()}`, { cache: "no-store" });
    if (!response.ok) throw new Error("Invalid search");
    renderResults(await response.json());
  } catch (error) {
    resultsRoot.replaceChildren();
    addText(resultsRoot, "div", "The local search request could not be completed.", "search-empty");
    resultCount.textContent = "Search unavailable";
  }
}

async function showEvidence(sourceRecordId) {
  evidencePanel.setAttribute("aria-hidden", "false");
  evidencePanel.classList.add("open");
  evidenceContent.replaceChildren();
  addText(evidenceContent, "p", "Loading local provenance…", "evidence-loading");
  const response = await fetch(`/api/v1/search/evidence?source_record_id=${encodeURIComponent(sourceRecordId)}`, { cache: "no-store" });
  if (!response.ok) {
    evidenceContent.replaceChildren();
    addText(evidenceContent, "p", "Evidence is unavailable.");
    return;
  }
  const evidence = await response.json();
  evidenceContent.replaceChildren();
  const fields = [
    ["Connector", evidence.connector_id], ["Source type", evidence.source_type],
    ["Owner scope", evidence.owner_scope], ["Original time", formatDate(evidence.original_timestamp)],
    ["Collected", formatDate(evidence.collected_at)], ["Content hash", evidence.content_hash],
    ["Evidence copy", evidence.local_evidence_path], ["Network origin", evidence.network_origin ? "Yes" : "No"],
  ];
  fields.forEach(([name, value]) => {
    const row = document.createElement("div");
    row.className = "evidence-row";
    addText(row, "span", name);
    addText(row, "strong", value || "—");
    evidenceContent.append(row);
  });
  addText(evidenceContent, "h3", "Observed evidence");
  evidence.observations.forEach((observation) => {
    const item = document.createElement("article");
    item.className = "evidence-observation";
    addText(item, "span", `${label(observation.claim_status)} · ${formatDate(observation.timestamp)}`);
    addText(item, "p", observation.text);
    evidenceContent.append(item);
  });
}

async function loadOptions() {
  const response = await fetch("/api/v1/search/options", { cache: "no-store" });
  if (!response.ok) return;
  const options = await response.json();
  const memoryRoot = document.querySelector("#memory-types");
  const knownTypes = ["observation", "episode", "entity", "signal", "note"];
  const counts = Object.fromEntries(options.memory_types.map((item) => [item.id, item.count]));
  knownTypes.forEach((type) => {
    const wrapper = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = "type";
    input.value = type;
    wrapper.append(input, document.createTextNode(` ${label(type)} (${counts[type] || 0})`));
    memoryRoot.append(wrapper);
  });
  [["#connector", options.connectors], ["#source-type", options.source_types]].forEach(([selector, items]) => {
    const select = document.querySelector(selector);
    items.forEach((item) => {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = `${label(item.id)} (${item.count})`;
      select.append(option);
    });
  });
}

function hydrateFromLocation() {
  const initial = new URLSearchParams(window.location.search);
  for (const [key, value] of initial.entries()) {
    const field = form.elements.namedItem(key);
    if (!field) continue;
    if (field instanceof RadioNodeList) {
      [...field].filter((item) => item.value === value).forEach((item) => { item.checked = true; });
    } else {
      field.value = value;
    }
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  offset = 0;
  runSearch();
});
form.addEventListener("change", updateFilterCount);
const confidence = form.elements.confidence;
confidence.addEventListener("input", () => {
  document.querySelector("#confidence-output").textContent = confidence.value === "0" ? "Any" : `${Math.round(confidence.value * 100)}%`;
  updateFilterCount();
});
document.querySelector("#clear-filters").addEventListener("click", () => {
  const query = form.elements.q.value;
  form.reset();
  form.elements.q.value = query;
  document.querySelector("#confidence-output").textContent = "Any";
  offset = 0;
  runSearch();
});
previousPage.addEventListener("click", () => { offset = Math.max(0, offset - pageSize); runSearch(); });
nextPage.addEventListener("click", () => { offset += pageSize; runSearch(); });
document.querySelector("#close-evidence").addEventListener("click", () => {
  evidencePanel.classList.remove("open");
  evidencePanel.setAttribute("aria-hidden", "true");
});

loadOptions().catch(() => {}).finally(() => { hydrateFromLocation(); runSearch(); });
