const canvas = document.querySelector("#graph-canvas");
const context = canvas.getContext("2d");
const filters = document.querySelector("#graph-filters");
const graphEmpty = document.querySelector("#graph-empty");
const graphLoading = document.querySelector("#graph-loading");
const edgePanel = document.querySelector("#edge-panel");
const edgeContent = document.querySelector("#edge-content");
const palette = ["#c7f36b", "#72d5c5", "#d7a86e", "#b99af2", "#ef8f87", "#8eb7ed", "#d5d071"];
const state = { nodes: [], edges: [], selected: null, zoom: 1, panX: 0, panY: 0, frames: 0, dragging: null, pointerStart: null };

function addText(parent, tag, text, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  parent.append(element);
  return element;
}

function typeColor(type) {
  let hash = 0;
  for (const character of type) hash = ((hash << 5) - hash + character.charCodeAt(0)) | 0;
  return palette[Math.abs(hash) % palette.length];
}

function resizeCanvas() {
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.floor(rect.width * ratio));
  canvas.height = Math.max(1, Math.floor(rect.height * ratio));
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  draw();
}

function screenToWorld(x, y) {
  return { x: (x - state.panX) / state.zoom, y: (y - state.panY) / state.zoom };
}

function nodeAt(point) {
  const world = screenToWorld(point.x, point.y);
  return [...state.nodes].reverse().find((node) => Math.hypot(world.x - node.x, world.y - node.y) <= node.radius + 5 / state.zoom);
}

function distanceToSegment(point, start, end) {
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const length = dx * dx + dy * dy;
  const t = length ? Math.max(0, Math.min(1, ((point.x - start.x) * dx + (point.y - start.y) * dy) / length)) : 0;
  return Math.hypot(point.x - (start.x + t * dx), point.y - (start.y + t * dy));
}

function edgeAt(point) {
  const world = screenToWorld(point.x, point.y);
  return [...state.edges].reverse().find((edge) => {
    const source = state.nodes.find((node) => node.id === edge.from_entity_id);
    const target = state.nodes.find((node) => node.id === edge.to_entity_id);
    return source && target && distanceToSegment(world, source, target) < 7 / state.zoom;
  });
}

function draw() {
  const rect = canvas.getBoundingClientRect();
  context.clearRect(0, 0, rect.width, rect.height);
  context.save();
  context.translate(state.panX, state.panY);
  context.scale(state.zoom, state.zoom);
  state.edges.forEach((edge) => {
    const source = state.nodes.find((node) => node.id === edge.from_entity_id);
    const target = state.nodes.find((node) => node.id === edge.to_entity_id);
    if (!source || !target) return;
    context.beginPath();
    context.moveTo(source.x, source.y);
    context.lineTo(target.x, target.y);
    context.strokeStyle = edge.claim_status === "inferred" ? "rgba(230,196,111,.42)" : edge.claim_status === "user_confirmed" ? "rgba(199,243,107,.68)" : "rgba(155,162,150,.35)";
    context.lineWidth = Math.max(.7, 1.8 * edge.confidence) / state.zoom ** .25;
    context.setLineDash(edge.claim_status === "inferred" ? [5, 5] : []);
    context.stroke();
  });
  context.setLineDash([]);
  state.nodes.forEach((node) => {
    const selected = state.selected?.id === node.id;
    context.beginPath();
    context.arc(node.x, node.y, node.radius + (selected ? 4 : 0), 0, Math.PI * 2);
    context.fillStyle = selected ? "rgba(199,243,107,.18)" : "rgba(13,15,13,.96)";
    context.fill();
    context.lineWidth = selected ? 2.5 : 1.4;
    context.strokeStyle = typeColor(node.type);
    context.stroke();
    context.fillStyle = "#eff1e9";
    context.font = `${selected ? 12 : 11}px ui-monospace, monospace`;
    context.textAlign = "center";
    context.textBaseline = "top";
    const label = node.canonical_name.length > 25 ? `${node.canonical_name.slice(0, 23)}…` : node.canonical_name;
    context.fillText(label, node.x, node.y + node.radius + 7);
    if (node.has_more_neighbors) {
      context.beginPath();
      context.arc(node.x + node.radius - 1, node.y - node.radius + 1, 3.5, 0, Math.PI * 2);
      context.fillStyle = "#c7f36b";
      context.fill();
    }
  });
  context.restore();
}

function simulate() {
  if (state.frames <= 0 || !state.nodes.length) return draw();
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  for (let i = 0; i < state.nodes.length; i += 1) {
    const a = state.nodes[i];
    if (state.dragging?.node === a) continue;
    let fx = (width / 2 - a.x) * 0.0008;
    let fy = (height / 2 - a.y) * 0.0008;
    for (let j = 0; j < state.nodes.length; j += 1) {
      if (i === j) continue;
      const b = state.nodes[j];
      const dx = a.x - b.x;
      const dy = a.y - b.y;
      const distanceSquared = Math.max(100, dx * dx + dy * dy);
      fx += (dx / Math.sqrt(distanceSquared)) * (260 / distanceSquared);
      fy += (dy / Math.sqrt(distanceSquared)) * (260 / distanceSquared);
    }
    a.vx = (a.vx + fx) * 0.92;
    a.vy = (a.vy + fy) * 0.92;
  }
  state.edges.forEach((edge) => {
    const a = state.nodes.find((node) => node.id === edge.from_entity_id);
    const b = state.nodes.find((node) => node.id === edge.to_entity_id);
    if (!a || !b) return;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const distance = Math.max(1, Math.hypot(dx, dy));
    const force = (distance - 135) * 0.0017;
    if (state.dragging?.node !== a) { a.vx += dx / distance * force; a.vy += dy / distance * force; }
    if (state.dragging?.node !== b) { b.vx -= dx / distance * force; b.vy -= dy / distance * force; }
  });
  state.nodes.forEach((node) => {
    if (state.dragging?.node !== node) { node.x += node.vx; node.y += node.vy; }
  });
  state.frames -= 1;
  draw();
  requestAnimationFrame(simulate);
}

function fitGraph() {
  if (!state.nodes.length) return;
  const xs = state.nodes.map((node) => node.x);
  const ys = state.nodes.map((node) => node.y);
  const minX = Math.min(...xs) - 60;
  const maxX = Math.max(...xs) + 60;
  const minY = Math.min(...ys) - 60;
  const maxY = Math.max(...ys) + 60;
  state.zoom = Math.max(.2, Math.min(2, Math.min(canvas.clientWidth / (maxX - minX), canvas.clientHeight / (maxY - minY))));
  state.panX = (canvas.clientWidth - (minX + maxX) * state.zoom) / 2;
  state.panY = (canvas.clientHeight - (minY + maxY) * state.zoom) / 2;
  draw();
}

function selectNode(node) {
  state.selected = node;
  document.querySelector("#selection-title").textContent = node.canonical_name;
  document.querySelector("#selection-summary").textContent = `${node.type} · ${Math.round(node.confidence * 100)}% confidence · ${node.claim_status.replaceAll("_", " ")}`;
  const meta = document.querySelector("#selection-meta");
  meta.replaceChildren();
  [["Connections", node.degree], ["Connectors", node.connectors.join(", ") || "No source connector"], ["Aliases", node.aliases.join(", ") || "None"], ["More neighbors", node.has_more_neighbors ? "Available" : "Loaded"]].forEach(([key, value]) => {
    const row = document.createElement("div"); addText(row, "span", key); addText(row, "strong", String(value)); meta.append(row);
  });
  document.querySelector("#expand-node").disabled = false;
  draw();
}

function formParameters(center) {
  const parameters = new URLSearchParams();
  const data = new FormData(filters);
  for (const [key, raw] of data.entries()) {
    const value = String(raw).trim();
    if (!value || key === "hide_inferred" || key === "confirmed_only" || (key === "confidence" && value === "0")) continue;
    parameters.set(key, value);
  }
  parameters.set("include_inferred", filters.elements.hide_inferred.checked ? "false" : "true");
  parameters.set("confirmed_only", filters.elements.confirmed_only.checked ? "true" : "false");
  parameters.set("limit", "100");
  if (center) { parameters.set("center", center); parameters.set("depth", "1"); }
  return parameters;
}

async function loadGraph(center = null) {
  graphLoading.hidden = false;
  graphEmpty.hidden = true;
  const previousPositions = Object.fromEntries(state.nodes.map((node) => [node.id, node]));
  const response = await fetch(`/api/v1/graph?${formParameters(center)}`, { cache: "no-store" });
  if (!response.ok) { graphLoading.textContent = "The local graph request could not be completed."; return; }
  const data = await response.json();
  state.nodes = data.nodes.map((node, index) => {
    const previous = previousPositions[node.id];
    const angle = index / Math.max(1, data.nodes.length) * Math.PI * 2;
    return { ...node, x: previous?.x ?? canvas.clientWidth / 2 + Math.cos(angle) * (100 + index * 3), y: previous?.y ?? canvas.clientHeight / 2 + Math.sin(angle) * (100 + index * 3), vx: 0, vy: 0, radius: 8 + Math.min(9, Math.sqrt(node.degree) * 2) };
  });
  state.edges = data.edges;
  state.selected = center ? state.nodes.find((node) => node.id === center) || null : null;
  state.frames = 180;
  graphLoading.hidden = true;
  graphEmpty.hidden = state.nodes.length > 0;
  document.querySelector("#graph-count").textContent = `${state.nodes.length} nodes · ${state.edges.length} links${data.truncated ? " · truncated" : ""}`;
  renderLegend();
  simulate();
  setTimeout(fitGraph, 120);
}

function renderLegend() {
  const root = document.querySelector("#graph-legend"); root.replaceChildren();
  [...new Set(state.nodes.map((node) => node.type))].sort().forEach((type) => {
    const row = document.createElement("div"); const dot = document.createElement("i"); dot.style.background = typeColor(type); row.append(dot, document.createTextNode(type)); root.append(row);
  });
}

async function showEdge(edge) {
  edgePanel.classList.add("open"); edgePanel.setAttribute("aria-hidden", "false"); edgeContent.replaceChildren(); addText(edgeContent, "p", "Loading supporting observations…");
  const response = await fetch(`/api/v1/graph/edge-evidence?edge_id=${encodeURIComponent(edge.id)}`, { cache: "no-store" });
  if (!response.ok) { edgeContent.textContent = "Evidence unavailable."; return; }
  const data = await response.json(); edgeContent.replaceChildren();
  document.querySelector("#edge-title").textContent = `${data.source_name} → ${data.target_name}`;
  [["Relationship", data.relationship], ["Status", data.claim_status.replaceAll("_", " ")], ["Confidence", `${Math.round(data.confidence * 100)}%`], ["Evidence count", data.evidence.length]].forEach(([name, value]) => {
    const row = document.createElement("div"); row.className = "evidence-row"; addText(row, "span", name); addText(row, "strong", String(value)); edgeContent.append(row);
  });
  addText(edgeContent, "h3", "Why this relationship exists");
  if (!data.evidence.length) addText(edgeContent, "p", "No supporting Observation is attached. This relationship should be treated as unsupported.");
  data.evidence.forEach((evidence) => { const item = document.createElement("article"); item.className = "evidence-observation"; addText(item, "span", `${evidence.connector_id} · ${evidence.claim_status}`); addText(item, "p", evidence.text); addText(item, "small", evidence.source_uri); edgeContent.append(item); });
}

async function loadOptions() {
  const response = await fetch("/api/v1/graph/options", { cache: "no-store" }); if (!response.ok) return;
  const data = await response.json();
  [["#graph-entity-type", data.entity_types], ["#graph-connector", data.connectors]].forEach(([selector, items]) => { const select = document.querySelector(selector); items.forEach((item) => { const option = document.createElement("option"); option.value = item.id; option.textContent = `${item.id} (${item.count})`; select.append(option); }); });
}

canvas.addEventListener("wheel", (event) => { event.preventDefault(); const rect = canvas.getBoundingClientRect(); const point = { x: event.clientX - rect.left, y: event.clientY - rect.top }; const before = screenToWorld(point.x, point.y); state.zoom = Math.max(.15, Math.min(5, state.zoom * (event.deltaY < 0 ? 1.12 : .89))); state.panX = point.x - before.x * state.zoom; state.panY = point.y - before.y * state.zoom; draw(); }, { passive: false });
canvas.addEventListener("pointerdown", (event) => { canvas.setPointerCapture(event.pointerId); const rect = canvas.getBoundingClientRect(); const point = { x: event.clientX - rect.left, y: event.clientY - rect.top }; const node = nodeAt(point); state.pointerStart = { ...point, panX: state.panX, panY: state.panY }; state.dragging = node ? { node } : { pan: true }; });
canvas.addEventListener("pointermove", (event) => { if (!state.dragging) return; const rect = canvas.getBoundingClientRect(); const point = { x: event.clientX - rect.left, y: event.clientY - rect.top }; if (state.dragging.node) { const world = screenToWorld(point.x, point.y); state.dragging.node.x = world.x; state.dragging.node.y = world.y; state.dragging.node.vx = 0; state.dragging.node.vy = 0; } else { state.panX = state.pointerStart.panX + point.x - state.pointerStart.x; state.panY = state.pointerStart.panY + point.y - state.pointerStart.y; } draw(); });
canvas.addEventListener("pointerup", (event) => { const rect = canvas.getBoundingClientRect(); const point = { x: event.clientX - rect.left, y: event.clientY - rect.top }; const moved = Math.hypot(point.x - state.pointerStart.x, point.y - state.pointerStart.y); state.dragging = null; if (moved < 5) { const node = nodeAt(point); if (node) selectNode(node); else { const edge = edgeAt(point); if (edge) showEdge(edge); } } });
canvas.addEventListener("dblclick", (event) => { const rect = canvas.getBoundingClientRect(); const node = nodeAt({ x: event.clientX - rect.left, y: event.clientY - rect.top }); if (node) { selectNode(node); loadGraph(node.id); } });
filters.addEventListener("submit", (event) => { event.preventDefault(); loadGraph(); });
filters.elements.confidence.addEventListener("input", () => { document.querySelector("#graph-confidence").textContent = filters.elements.confidence.value === "0" ? "Any" : `${Math.round(filters.elements.confidence.value * 100)}%`; });
document.querySelector("#expand-node").addEventListener("click", () => state.selected && loadGraph(state.selected.id));
document.querySelector("#collapse-graph").addEventListener("click", () => loadGraph());
document.querySelector("#zoom-in").addEventListener("click", () => { state.zoom = Math.min(5, state.zoom * 1.25); draw(); });
document.querySelector("#zoom-out").addEventListener("click", () => { state.zoom = Math.max(.15, state.zoom / 1.25); draw(); });
document.querySelector("#fit-graph").addEventListener("click", fitGraph);
document.querySelector("#close-edge").addEventListener("click", () => { edgePanel.classList.remove("open"); edgePanel.setAttribute("aria-hidden", "true"); });
window.addEventListener("resize", resizeCanvas);
resizeCanvas(); loadOptions().catch(() => {}).finally(() => loadGraph());
