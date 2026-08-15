function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function empty(target, message) {
  target.replaceChildren(node("div", message, "empty"));
}

function renderSummary(data) {
  const enabled = data.plugins.filter((plugin) => plugin.enabled).length;
  const network = data.plugins.filter((plugin) => plugin.network_required).length;
  const values = [
    ["Installed", data.plugins.length, "manifests"],
    ["Enabled", enabled, "explicit"],
    ["Network", network, "declared"],
    ["Events", data.network_events.length, "audited"],
  ];
  const root = document.querySelector("#plugin-summary");
  root.replaceChildren(...values.map(([label, value, suffix]) => {
    const card = node("article", undefined, "stat");
    card.append(node("div", label, "stat-label"));
    const amount = node("div", String(value), "stat-value");
    amount.append(node("small", suffix));
    card.append(amount);
    return card;
  }));
}

function renderPlugins(data) {
  const root = document.querySelector("#plugin-list");
  root.replaceChildren();
  if (!data.plugins.length) {
    empty(root, "No plugin manifests are installed. Built-in adapters stay off until installed from the local CLI.");
    return;
  }
  data.plugins.forEach((plugin) => {
    const card = node("article", undefined, "plugin-card");
    const heading = node("div", undefined, "plugin-card-heading");
    const title = node("div");
    title.append(node("span", plugin.network_required ? "Network required" : "Offline", `connector-mode ${plugin.network_required ? "network" : ""}`));
    title.append(node("h3", plugin.name));
    title.append(node("p", `${plugin.id} · v${plugin.version}`));
    heading.append(title, node("strong", plugin.enabled ? "Enabled" : "Disabled", plugin.enabled ? "safe" : "muted"));
    card.append(heading);

    const permission = plugin.permission_event;
    const rows = [
      ["Adapter", plugin.adapter_id],
      ["Permission", permission ? permission.action : "not granted"],
      ["Destinations", plugin.manifest.network.destinations.join(", ") || "none"],
      ["Inputs sent", plugin.inputs.join(", ")],
      ["Secrets", plugin.permissions.secrets.join(", ") || "none"],
      ["License", plugin.license_spdx],
    ];
    const details = node("div", undefined, "plugin-details");
    rows.forEach(([label, value]) => {
      const row = node("div");
      row.append(node("span", label), node("strong", value));
      details.append(row);
    });
    card.append(details);
    root.append(card);
  });
}

function renderCatalog(data) {
  const root = document.querySelector("#plugin-catalog");
  root.replaceChildren();
  if (!data.catalog.length) {
    empty(root, "No reviewed built-in adapters are available.");
    return;
  }
  data.catalog.forEach((adapter) => {
    const card = node("article", undefined, "plugin-card catalog-card");
    const heading = node("div", undefined, "plugin-card-heading");
    const title = node("div");
    title.append(node("span", "Network required", "connector-mode network"));
    title.append(node("h3", adapter.name));
    title.append(node("p", `${adapter.id} · v${adapter.version}`));
    heading.append(title, node("strong", adapter.installed ? "Installed" : "Not installed", adapter.installed ? "safe" : "muted"));
    card.append(heading, node("p", adapter.purpose, "catalog-purpose"));
    const details = node("div", undefined, "plugin-details");
    [
      ["Sends", adapter.inputs.join(", ")],
      ["Destination", adapter.destinations.join(", ")],
      ["Operation", "One public GET · no redirects"],
      ["License", adapter.license_spdx],
    ].forEach(([label, value]) => {
      const row = node("div");
      row.append(node("span", label), node("strong", value));
      details.append(row);
    });
    card.append(details);
    root.append(card);
  });
}

function renderEvents(data) {
  const root = document.querySelector("#network-activity");
  root.replaceChildren();
  if (!data.network_events.length) {
    empty(root, "No network plugin activity has been recorded.");
    return;
  }
  data.network_events.forEach((event) => {
    const row = node("article", undefined, "audit-item");
    const top = node("div", undefined, "audit-topline");
    top.append(node("strong", event.plugin_id), node("span", event.status));
    row.append(top, node("p", `${event.destination} · ${event.purpose}`));
    row.append(node("small", `Sent fields: ${event.data_sent.fields.join(", ") || "none"} · stored ${event.results_stored}`));
    root.append(row);
  });
}

function renderRuns(data) {
  const root = document.querySelector("#plugin-runs");
  root.replaceChildren();
  if (!data.runs.length) {
    empty(root, "No plugin has run. Installing a manifest never executes it.");
    return;
  }
  data.runs.forEach((run) => {
    const row = node("article", undefined, "audit-item");
    const top = node("div", undefined, "audit-topline");
    top.append(node("strong", run.plugin_id), node("span", run.status));
    row.append(top, node("p", `${run.result_count} normalized result${run.result_count === 1 ? "" : "s"}`));
    row.append(node("small", `${run.network_access ? "Network-capable" : "Offline"} · external transmission ${run.external_transmission ? "recorded" : "none"}`));
    if (run.error) row.append(node("p", run.error, "audit-error"));
    root.append(row);
  });
}

fetch("/api/v1/plugins", { cache: "no-store" })
  .then((response) => {
    if (!response.ok) throw new Error("Plugin state unavailable");
    return response.json();
  })
  .then((data) => {
    renderSummary(data);
    renderCatalog(data);
    renderPlugins(data);
    renderEvents(data);
    renderRuns(data);
    document.querySelector("#plugin-mode").textContent = data.network_mode === "offline" ? "Offline Mode · network blocked" : "Research Mode · granted plugins only";
    document.querySelector("#plugin-status").textContent = "2 reviewed adapters · no arbitrary code";
  })
  .catch(() => {
    empty(document.querySelector("#plugin-list"), "Could not read local plugin state.");
    empty(document.querySelector("#plugin-catalog"), "Could not read the built-in adapter catalog.");
    document.querySelector("#plugin-status").textContent = "Plugin framework unavailable";
  });
