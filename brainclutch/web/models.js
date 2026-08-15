function addText(parent, tag, value, className) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.textContent = value;
  parent.append(node);
  return node;
}

function render(data) {
  const overview = document.querySelector("#model-overview");
  overview.replaceChildren();
  const items = [
    ["Provider", data.provider],
    ["Endpoint", data.endpoint],
    ["Generation model", data.generation_model || "Not configured"],
    ["Embedding model", data.embedding_model || "Not configured"],
  ];
  items.forEach(([label, value]) => {
    const card = document.createElement("article");
    addText(card, "span", label, "kicker");
    addText(card, "strong", value);
    overview.append(card);
  });
  const badge = document.createElement("article");
  badge.className = data.available ? "model-state available" : "model-state unavailable";
  addText(badge, "span", data.available ? "Connected" : "Not running");
  addText(badge, "strong", data.available ? `${data.models.length} model${data.models.length === 1 ? "" : "s"} visible` : "Start your local server");
  overview.append(badge);

  const counts = document.querySelector("#ai-counts");
  counts.replaceChildren();
  Object.entries(data.counts).forEach(([key, value]) => {
    const row = document.createElement("div");
    addText(row, "span", key.replaceAll("_", " "));
    addText(row, "strong", Number(value).toLocaleString());
    counts.append(row);
  });

  const runs = document.querySelector("#model-runs");
  runs.replaceChildren();
  if (!data.runs.length) {
    addText(runs, "div", "No local model runs yet. Use the CLI to summarize, extract, or embed selected memory.", "empty");
  } else {
    data.runs.forEach((item) => {
      const row = document.createElement("article");
      row.className = "run-row";
      addText(row, "span", item.operation, "run-operation");
      const detail = document.createElement("div");
      addText(detail, "strong", item.model);
      addText(detail, "p", `${item.provider} · ${new Date(item.started_at).toLocaleString()}`);
      row.append(detail);
      addText(row, "span", item.status, `run-status ${item.status}`);
      runs.append(row);
    });
  }
  document.querySelector("#status").textContent = data.available ? "Local model server online" : "Core online · model server offline";
}

fetch("/api/v1/ai/status", { cache: "no-store" })
  .then((response) => { if (!response.ok) throw new Error("status unavailable"); return response.json(); })
  .then(render)
  .catch(() => { document.querySelector("#status").textContent = "Local AI status unavailable"; });
