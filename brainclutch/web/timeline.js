const form = document.querySelector("#timeline-filters");
const timeline = document.querySelector("#timeline");
const count = document.querySelector("#timeline-count");
const title = document.querySelector("#timeline-title");
const previous = document.querySelector("#timeline-previous");
const next = document.querySelector("#timeline-next");
const pageStatus = document.querySelector("#timeline-page-status");
const pageSize = 100;
let offset = 0;
let total = 0;

function addText(parent, tag, text, className) { const element = document.createElement(tag); if (className) element.className = className; element.textContent = text; parent.append(element); return element; }
function pretty(value) { return String(value || "unknown").replaceAll("_", " "); }
function dateTime(value) { const date = new Date(value); return Number.isNaN(date.valueOf()) ? value : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }); }
function parameters() { const output = new URLSearchParams(); for (const [key, raw] of new FormData(form).entries()) { const value = String(raw).trim(); if (value) output.set(key, value); } output.set("limit", pageSize); output.set("offset", offset); return output; }

function render(data) {
  total = data.total; timeline.replaceChildren(); timeline.setAttribute("aria-busy", "false");
  const query = form.elements.q.value.trim(); title.textContent = query ? `Episodes matching “${query}”` : "All episodes"; count.textContent = `${total.toLocaleString()} ${total === 1 ? "episode" : "episodes"}`;
  if (!data.groups.length) addText(timeline, "div", "No Episodes match these filters. Session history has not been altered.", "search-empty");
  data.groups.forEach((group) => {
    const section = document.createElement("section"); section.className = "timeline-group";
    const heading = document.createElement("header"); addText(heading, "h3", group.label); addText(heading, "span", `${group.episodes.length} shown`); section.append(heading);
    const track = document.createElement("div"); track.className = "timeline-track";
    group.episodes.forEach((episode) => {
      const item = document.createElement("article"); item.className = "timeline-episode";
      const marker = document.createElement("i"); item.append(marker);
      const body = document.createElement("div"); body.className = "timeline-episode-body";
      const top = document.createElement("div"); top.className = "timeline-episode-top"; addText(top, "time", dateTime(episode.occurred_at)); addText(top, "span", pretty(episode.claim_status), `result-status status-${episode.claim_status}`); body.append(top);
      addText(body, "h4", episode.title); addText(body, "p", episode.summary);
      const meta = document.createElement("div"); meta.className = "result-meta"; addText(meta, "span", episode.connector_id); addText(meta, "span", episode.source_type); addText(meta, "span", `Session ${episode.session_id || "not supplied"}`); addText(meta, "span", `${Math.round(episode.confidence * 100)}% confidence`); body.append(meta);
      const source = document.createElement("a"); source.href = `/search?source=${encodeURIComponent(episode.source_uri)}`; source.textContent = "Find related evidence"; source.className = "timeline-source-link"; body.append(source);
      item.append(body); track.append(item);
    });
    section.append(track); timeline.append(section);
  });
  const page = total ? Math.floor(offset / pageSize) + 1 : 0; const pages = total ? Math.ceil(total / pageSize) : 0; pageStatus.textContent = `Page ${page} of ${pages}`; previous.disabled = offset === 0; next.disabled = offset + pageSize >= total;
}

async function loadTimeline() { timeline.setAttribute("aria-busy", "true"); count.textContent = "Reading local chronology…"; const response = await fetch(`/api/v1/timeline?${parameters()}`, { cache: "no-store" }); if (!response.ok) { timeline.textContent = "The local timeline request could not be completed."; return; } render(await response.json()); }
async function loadOptions() { const response = await fetch("/api/v1/timeline/options", { cache: "no-store" }); if (!response.ok) return; const data = await response.json(); [["#timeline-connector", data.connectors], ["#timeline-source-type", data.source_types]].forEach(([selector, items]) => { const select = document.querySelector(selector); items.forEach((item) => { const option = document.createElement("option"); option.value = item.id; option.textContent = `${pretty(item.id)} (${item.count})`; select.append(option); }); }); }
form.addEventListener("submit", (event) => { event.preventDefault(); offset = 0; loadTimeline(); });
form.elements.granularity.addEventListener("change", () => { offset = 0; loadTimeline(); });
previous.addEventListener("click", () => { offset = Math.max(0, offset - pageSize); loadTimeline(); });
next.addEventListener("click", () => { offset += pageSize; loadTimeline(); });
loadOptions().catch(() => {}).finally(loadTimeline);
