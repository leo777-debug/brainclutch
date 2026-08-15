const labels = {
  source_records: "Source records",
  observations: "Observations",
  episodes: "Episodes",
  entities: "Entities",
  signals: "Signals",
  notes: "Notes",
  edges: "Graph edges",
};

const visibleStats = ["source_records", "observations", "entities", "episodes"];

function display(value) {
  if (value === false) return "Off";
  if (value === true) return "On";
  return String(value).replaceAll("_", " ");
}

function render(data) {
  document.querySelector("#stats").innerHTML = visibleStats.map((key) => `
    <article class="stat">
      <div class="stat-label">${labels[key]}</div>
      <div class="stat-value">${Number(data.stats[key]).toLocaleString()}<small>local</small></div>
    </article>
  `).join("");

  const rows = [
    ["Storage", data.privacy.storage_location, true],
    ["AI inference", data.privacy.ai_inference, true],
    ["Brainclutch cloud", data.privacy.brainclutch_cloud, true],
    ["Telemetry", data.privacy.telemetry, true],
    ["Network mode", data.privacy.network_mode, true],
    ["Source write capability", data.privacy.source_write_capability, true],
    ["Network events", data.privacy.network_events, data.privacy.network_events === 0],
    ["Local MCP", data.privacy.mcp.enabled ? "authenticated" : "disabled", true],
    ["MCP domains", data.privacy.mcp.allowed_domains.join(", "), true],
  ];
  const privacy = document.querySelector("#privacy");
  privacy.replaceChildren();
  rows.forEach(([label, value, safe]) => {
    const row = document.createElement("div");
    row.className = "privacy-row";
    const name = document.createElement("span");
    name.textContent = label;
    const state = document.createElement("strong");
    if (safe) state.className = "safe";
    state.textContent = display(value);
    row.append(name, state);
    privacy.append(row);
  });

  const recent = document.querySelector("#recent");
  recent.replaceChildren();
  if (data.recent.length) {
    data.recent.forEach((item) => {
      const row = document.createElement("div");
      row.className = "recent-item";
      const kind = document.createElement("span");
      kind.textContent = item.kind;
      const title = document.createElement("p");
      title.textContent = item.title;
      row.append(kind, title);
      recent.append(row);
    });
  } else {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "The core is ready. Import local evidence to make it searchable here.";
    recent.append(empty);
  }
  document.querySelector("#status").textContent = "Core online · localhost only";
}

function renderConnectors(data) {
  const root = document.querySelector("#connectors");
  root.replaceChildren();
  data.connectors.filter((connector) => connector.id !== "brainclutch-core").forEach((connector) => {
    const card = document.createElement("article");
    card.className = "connector";
    const mode = document.createElement("span");
    mode.className = "connector-mode";
    mode.textContent = connector.network_required ? "Network required" : "Offline";
    const name = document.createElement("h3");
    name.textContent = connector.name;
    const status = document.createElement("p");
    status.textContent = `${connector.source_records} records · ${connector.last_status.replaceAll("_", " ")}`;
    card.append(mode, name, status);
    root.append(card);
  });
}

fetch("/api/v1/overview", { cache: "no-store" })
  .then((response) => {
    if (!response.ok) throw new Error("Local core unavailable");
    return response.json();
  })
  .then(render)
  .catch(() => {
    document.querySelector("#status").textContent = "Local core unavailable";
    document.querySelector("#stats").innerHTML = `<div class="empty">Could not read the local database.</div>`;
  });

fetch("/api/v1/connectors", { cache: "no-store" })
  .then((response) => response.json())
  .then(renderConnectors)
  .catch(() => {
    document.querySelector("#connectors").textContent = "Connector status unavailable.";
  });
