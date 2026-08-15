const categoryCopy = {
  current_projects: ["Current projects", "Projects and repositories with recent supporting evidence."],
  important_people: ["Important people", "People ranked by the strength of their evidence footprint."],
  organizations: ["Organizations", "Organizations present in the local knowledge graph."],
  topics: ["Topics", "Topics, technologies, and AI models that appear in memory."],
  recurring_interests: ["Recurring interests", "Thresholded behavioral Signals, always labeled as inference."],
  accounts: ["Accounts", "Accounts, usernames, email identities, and services."],
  domains: ["Domains", "Domains and websites represented in evidence."],
  recent_focus: ["Recent focus", "Evidence-backed projects and topics active in the recent window."],
  active_notes: ["Active notes", "Current intentions with traceable source observations."],
  recent_changes: ["Recent changes", "The latest immutable Episodes in the indexed history."],
  unresolved_questions: ["Unresolved questions", "Active question notes that still need resolution."],
};

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function formatCategory(value) {
  return categoryCopy[value]?.[0] || value.replaceAll("_", " ");
}

function renderStats(data) {
  const root = document.querySelector("#index-stats");
  root.replaceChildren();
  const entries = data.entries;
  const populated = data.category_order.filter((category) => data.categories[category].length).length;
  const inferred = entries.filter((item) => item.claim_status === "inferred").length;
  const observed = entries.filter((item) => item.claim_status === "observed" || item.claim_status === "user_confirmed").length;
  [["Visible entries", entries.length], ["Populated sections", populated], ["Observed / confirmed", observed], ["Inferred", inferred]].forEach(([label, value]) => {
    const card = node("article");
    card.append(node("span", label), node("strong", Number(value).toLocaleString()));
    root.append(card);
  });
}

function renderEntry(item) {
  const card = node("article", undefined, "index-entry");
  const top = node("div", undefined, "index-entry-top");
  top.append(node("span", item.claim_status.replaceAll("_", " "), `index-claim status-${item.claim_status}`));
  top.append(node("span", `${Math.round(item.confidence * 100)}%`, "index-confidence"));
  card.append(top, node("h3", item.label), node("p", item.summary));
  const meta = node("div", undefined, "index-entry-meta");
  meta.append(node("span", `${item.evidence_observation_ids.length} evidence`));
  meta.append(node("span", item.source_type || "derived"));
  card.append(meta);
  const button = node("button", "Inspect evidence", "index-evidence-button");
  button.type = "button";
  button.addEventListener("click", () => openEvidence(item.id));
  card.append(button);
  return card;
}

function renderCategories(data) {
  const root = document.querySelector("#index-categories");
  root.replaceChildren();
  data.category_order.forEach((category) => {
    const section = node("section", undefined, "index-category");
    const heading = node("header");
    const number = String(data.category_order.indexOf(category) + 1).padStart(2, "0");
    const title = node("div");
    title.append(node("span", number, "index-number"), node("h2", formatCategory(category)));
    heading.append(title, node("p", categoryCopy[category][1]));
    section.append(heading);
    const entries = node("div", undefined, "index-entry-grid");
    if (data.categories[category].length) {
      data.categories[category].forEach((item) => entries.append(renderEntry(item)));
    } else {
      entries.append(node("div", "No evidence-backed entries in this generation.", "index-category-empty"));
    }
    section.append(entries);
    root.append(section);
  });
}

function renderHistory(data) {
  const root = document.querySelector("#index-history");
  root.replaceChildren();
  if (!data.history.length) {
    root.append(node("div", "No generations have been built yet.", "empty"));
    return;
  }
  data.history.forEach((run, index) => {
    const row = node("article", undefined, "index-history-row");
    row.append(node("span", index === 0 && run.status === "succeeded" ? "Current" : run.status, `run-status ${run.status}`));
    const detail = node("div");
    detail.append(node("strong", `${run.entry_count} entries`), node("p", new Date(run.finished_at || run.started_at).toLocaleString()));
    row.append(detail, node("span", run.id.slice(-10), "index-generation-id"));
    root.append(row);
  });
}

function render(data) {
  if (!data.generated) {
    document.querySelector("#generation-state").textContent = "No generation yet · run `brainclutch index refresh` locally";
    document.querySelector("#index-stats").replaceChildren();
    document.querySelector("#index-categories").replaceChildren(node("div", "Build the first local generation from the CLI. Source evidence will remain unchanged.", "empty"));
    renderHistory(data);
    document.querySelector("#status").textContent = "Clutch Index ready to build";
    return;
  }
  const generated = new Date(data.generation.finished_at).toLocaleString();
  document.querySelector("#generation-state").textContent = `Generation ${data.generation.id.slice(-8)} · ${generated}`;
  renderStats(data);
  renderCategories(data);
  renderHistory(data);
  document.querySelector("#status").textContent = `${data.entry_count} evidence-linked entries · local only`;
}

function loadIndex() {
  const params = new URLSearchParams(new FormData(document.querySelector("#index-filters")));
  [...params.entries()].forEach(([key, value]) => { if (!value) params.delete(key); });
  fetch(`/api/v1/clutch-index?${params}`, { cache: "no-store" })
    .then((response) => { if (!response.ok) throw new Error("Index unavailable"); return response.json(); })
    .then(render)
    .catch(() => { document.querySelector("#status").textContent = "Clutch Index unavailable"; });
}

function openEvidence(entryId) {
  fetch(`/api/v1/clutch-index/evidence?entry_id=${encodeURIComponent(entryId)}`, { cache: "no-store" })
    .then((response) => { if (!response.ok) throw new Error("Evidence unavailable"); return response.json(); })
    .then((data) => {
      const root = document.querySelector("#index-evidence-content");
      root.replaceChildren(node("span", formatCategory(data.category), "kicker"), node("h2", data.label), node("p", data.summary, "evidence-summary"));
      const facts = [["Status", data.claim_status], ["Confidence", `${Math.round(data.confidence * 100)}%`], ["Generation", data.generation_id], ["Source memory", `${data.source_type} · ${data.source_id}`], ["Evidence", data.evidence.length]];
      facts.forEach(([label, value]) => {
        const row = node("div", undefined, "evidence-row");
        row.append(node("span", label), node("strong", String(value)));
        root.append(row);
      });
      root.append(node("h3", "Supporting observations"));
      data.evidence.forEach((item) => {
        const observation = node("article", undefined, "evidence-observation");
        observation.append(node("span", `${item.owner_scope} · ${item.connector_id}`), node("p", item.text), node("small", `${item.timestamp || item.created_at} · ${item.source_uri}`));
        root.append(observation);
      });
      const panel = document.querySelector("#index-evidence");
      panel.classList.add("open");
      panel.setAttribute("aria-hidden", "false");
      document.querySelector("#index-evidence-close").focus();
    });
}

document.querySelector("#index-filters").addEventListener("submit", (event) => { event.preventDefault(); loadIndex(); });
document.querySelector("#index-evidence-close").addEventListener("click", () => {
  const panel = document.querySelector("#index-evidence");
  panel.classList.remove("open");
  panel.setAttribute("aria-hidden", "true");
});
document.addEventListener("keydown", (event) => { if (event.key === "Escape") document.querySelector("#index-evidence-close").click(); });
loadIndex();
