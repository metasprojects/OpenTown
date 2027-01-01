// text from the server or the user goes into the page as text, never as markup
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// The page: pick a place, size and scale, see what detail that buys, check the data, build, test on the PC.
// Talks to the local server only. Sizes: S.half is GAME metres (half the map width); real metres = game x scale.
const $ = (id) => document.getElementById(id);
const S = { lat: null, lon: null, half: 200, scale: 1, vexag: 1, target: "mid", rich: "normal", rings: null, plan: null, limits: null, tiers: {}, pins: [], aoi: null, drawing: false, draft: [] };
const TCOL = { full: "#FF4538", light: "#EDEBE6", shell: "#B4B8BE", block: "#7A7F87", far: "#4A4D53", mini: "#B4B8BE" };
const fmtM = (m) => (m >= 1000 ? `${(m / 1000).toFixed(m >= 10000 ? 0 : 1)} km` : `${Math.round(m)} m`);

// ------------------------------------------------------------------ map
const map = L.map("map", { zoomControl: true }).setView([47.6008, -122.3326], 15);
L.tileLayer("/tiles/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' }).addTo(map);
const ringLayer = L.layerGroup().addTo(map);

function squareAt(halfReal) {
  const dLat = halfReal / 110540, dLon = halfReal / (111320 * Math.cos(S.lat * Math.PI / 180));
  return [[S.lat - dLat, S.lon - dLon], [S.lat - dLat, S.lon + dLon], [S.lat + dLat, S.lon + dLon], [S.lat + dLat, S.lon - dLon]];
}

function drawRings() {
  ringLayer.clearLayers();
  if (S.lat === null) return;
  if (!S.aoi) ringLayer.addLayer(L.polygon(squareAt(S.half * S.scale), { color: "#EDEBE6", weight: 2, fill: false, dashArray: "6 4" }));
  const rings = (S.plan && S.plan.rings) || [];
  let prev = 0;
  for (const [tid, edge] of rings) {
    const e = Math.min(edge, S.half);
    if (e <= prev) continue;
    const col = TCOL[tid] || "#888";
    ringLayer.addLayer(L.polygon(squareAt(e * S.scale), { color: col, weight: tid === "full" ? 3 : 2, fill: tid === "full", fillOpacity: 0.12, interactive: false }));
    const nw = squareAt(e * S.scale)[3];
    ringLayer.addLayer(L.marker(nw, { interactive: false, icon: L.divIcon({ className: "", html: `<span class="ring-label" style="color:${col};border:1px solid ${col}">${(S.tiers[tid] || {}).short || tid}</span>`, iconAnchor: [0, 18] }) }));
    prev = e;
  }
  $("coords").textContent = `${S.lat.toFixed(5)}, ${S.lon.toFixed(5)}`;
  const lg = $("legend");
  lg.hidden = !rings.length;
  lg.innerHTML = rings.map(([tid]) => `<div><span class="sw" style="border-color:${TCOL[tid]}"></span>${(S.tiers[tid] || {}).label || tid}</div>`).join("");
}

function fitView() {
  if (S.lat === null) return;
  map.fitBounds(L.latLngBounds(squareAt(S.half * S.scale * 1.15)), { animate: true });
}

map.on("click", (e) => {
  if (S.drawing) { S.draft.push([e.latlng.lng, e.latlng.lat]); drawDraft(); return; }
  if (S.aoi) return;                                        // a drawn shape stays put until "square" is picked again
  S.lat = e.latlng.lat; S.lon = e.latlng.lng; namePlace(""); ready(); replan();
});

// any-shape maps: click corners, finish; the map, ground and play boundary follow the outline
const shapeLayer = L.layerGroup().addTo(map);
function drawDraft() {
  shapeLayer.clearLayers();
  const pts = (S.drawing ? S.draft : (S.aoi || [])).map(([lo, la]) => [la, lo]);
  if (pts.length >= 2) shapeLayer.addLayer(L.polygon(pts, { color: "#FF4538", weight: 2, dashArray: S.drawing ? "4 4" : null, fillOpacity: 0.05 }));
  for (const p of (S.drawing ? pts : [])) shapeLayer.addLayer(L.circleMarker(p, { radius: 4, color: "#FF4538", fillOpacity: 1 }));
}
function finishShape() {
  if (S.draft.length < 3) return;
  S.drawing = false; S.aoi = S.draft.slice(); S.draft = [];
  const lons = S.aoi.map((p) => p[0]), lats = S.aoi.map((p) => p[1]);
  S.lon = (Math.min(...lons) + Math.max(...lons)) / 2; S.lat = (Math.min(...lats) + Math.max(...lats)) / 2;
  const hx = (Math.max(...lons) - Math.min(...lons)) / 2 * 111320 * Math.cos(S.lat * Math.PI / 180);
  const hz = (Math.max(...lats) - Math.min(...lats)) / 2 * 110540;
  S.half = Math.min(S.limits.max_side_m / 2, Math.ceil(Math.max(hx, hz) / S.scale + 5));
  $("size").value = S.half * 2; $("size").disabled = true; sizeLabels();
  $("shapeDone").hidden = true; $("shapeHint").hidden = true;
  ready();
  S.rings = null; drawDraft(); fitView(); replan();
}
$("shapeDone").onclick = finishShape;
seg("shapeSeg", "m", (m) => {
  S.drawing = m === "draw"; S.draft = []; S.aoi = null; $("size").disabled = false;
  $("shapeDone").hidden = !S.drawing; $("shapeHint").hidden = !S.drawing; drawDraft(); replan();
});

// ------------------------------------------------------------------ search
$("searchInput").addEventListener("keydown", async (e) => {
  if (e.key !== "Enter") return;
  const q = e.target.value.trim(); if (!q) return;
  const ul = $("searchResults"); ul.hidden = false; ul.innerHTML = "<li>searching...</li>";
  const r = await (await fetch(`/api/search?q=${encodeURIComponent(q)}`)).json();
  if (r.error) { ul.innerHTML = `<li class="err">${esc(r.error)}</li>`; return; }
  ul.innerHTML = r.results.length ? "" : "<li>nothing found</li>";
  for (const x of r.results) {
    const li = document.createElement("li"); li.textContent = x.name;
    li.onclick = () => { ul.hidden = true; S.lat = x.lat; S.lon = x.lon; namePlace(x.name); ready(); fitView(); replan(); };
    ul.appendChild(li);
  }
});

function ready() { for (const id of ["makeBtn", "checkBtn", "buildBtn", "seriesAdd"]) $(id).disabled = false; $("map-hint").hidden = true; }
// the map is called after the place, until somebody types another name
const slug = (s) => s.normalize("NFKD").replace(/[^\x20-\x7e]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 26);
function namePlace(full) {
  const bits = String(full || "").split(",").map((q) => q.trim()).filter((q) => q && !/^\d/.test(q));
  const title = bits.length ? [bits[0], ...(bits.length > 2 ? [bits[Math.min(2, bits.length - 2)]] : bits.slice(1, 2))].filter((q, i, a) => a.indexOf(q) === i).join(", ").slice(0, 60)
    : S.lat === null ? "" : `A place at ${S.lat.toFixed(3)}, ${S.lon.toFixed(3)}`;
  if (!S.titleTyped) $("title").value = title;
  if (!S.nameTyped) $("mapName").value = slug(bits[0] || title) || (S.lat === null ? "my_map" : slug(`map ${S.lat.toFixed(3)} ${S.lon.toFixed(3)}`));   // a name in another script: its coordinates, so no two places share one
}
$("title").addEventListener("input", (e) => { S.titleTyped = !!e.target.value; });
$("mapName").addEventListener("input", (e) => { S.nameTyped = !!e.target.value; });

// ------------------------------------------------------------------ size, scale, target
function seg(id, attr, fn) {
  for (const b of $(id).querySelectorAll("button")) b.onclick = () => {
    for (const o of $(id).querySelectorAll("button")) { o.classList.toggle("on", o === b); o.setAttribute("aria-checked", o === b); }
    fn(b.dataset[attr]);
  };
}
// measured on Alfama, 300 m: 1,230 / 2,060 / 2,910 street things of 23,000 to 25,000 objects, the same voxels
const RICH_NOTE = { light: "about 40 % fewer signs, plants and street things. The whole map gets about 4 % lighter", normal: "what most maps should use",
  rich: "about 40 % more street things, further out from the start. The whole map gets only about 4 % heavier" };
function setRich(v) {
  S.rich = v;
  for (const o of $("rich").querySelectorAll("button")) { const on = o.dataset.r === v; o.classList.toggle("on", on); o.setAttribute("aria-checked", on); }
  $("richNote").textContent = RICH_NOTE[v];
}
// a card with 6 GB or less: start on "lite", a heavier town may never finish loading on it. What the player picks stays
function cardCheck(c) {
  if (!c || !c.small) return;
  if (!S.targetPicked) $("target").querySelector('[data-t="lite"]').click();
  $("cardNote").textContent = `your graphics card (${c.name}) has ${c.gb} GB of its own memory, so the tool starts on "lite". Heavier towns may not load on it.`;
  $("cardNote").hidden = false;
}
function sizeLabels() {
  const game = S.half * 2;
  $("sizeLbl").innerHTML = `${fmtM(game)} <small>in game</small>`;
  $("realCover").innerHTML = S.scale === 1 ? "1:1 · every metre is a real metre"
    : `covers <b>${fmtM(game * S.scale)}</b> of the real place · a 3.5 m floor is ${(35 / S.scale).toFixed(1)} voxels · you are a ${Math.round(1.8 * S.scale)} m giant`;
  $("vexagRow").hidden = S.scale === 1;
}
$("size").addEventListener("input", (e) => { S.half = +e.target.value / 2; S.rings = null; sizeLabels(); replan(); });
seg("scaleSeg", "s", (v) => { S.scale = +v; S.rings = null; sizeLabels(); fitView(); replan(); });
seg("target", "t", (v) => { S.targetPicked = true; S.target = v; S.rings = null; if (!S.richPicked) setRich(v === "lite" ? "light" : "normal"); replan(); });
seg("rich", "r", (v) => { S.richPicked = true; setRich(v); });
setRich("normal");
$("vexag").addEventListener("input", (e) => { S.vexag = +e.target.value; $("vexagLbl").textContent = `${S.vexag.toFixed(2).replace(/0$/, "")}x`; replan(); });
$("height_cap").addEventListener("change", () => replan());
if ($("hills")) $("hills").addEventListener("change", () => replan());     // gentle hills lower the lighting box
$("war").addEventListener("input", (e) => {
  const v = +e.target.value;
  $("warLbl").textContent = v === 0 ? "none" : v < 35 ? `${v}% · battle-scarred` : v < 70 ? `${v}% · heavy fighting` : `${v}% · ruins`;
});

// ------------------------------------------------------------------ the plan: what this size gets
let planTimer = null, planSeq = 0;
function replan() {
  clearTimeout(planTimer);
  planTimer = setTimeout(async () => {
    if (S.lat === null) { renderPlan(null); return; }
    const seq = ++planSeq;
    const body = { lat: S.lat, lon: S.lon, half: S.half, scale: S.scale, vexag: S.vexag, target: S.target, height_cap: +$("height_cap").value || 0, aoi: S.aoi,
                   hills: $("hills") ? $("hills").value : "gentle", pins: S.pins };
    if (S.rings) body.rings = S.rings;
    const p = await post("/api/plan", body);
    if (seq !== planSeq) return;
    if (p.error) { $("planNote").className = "note warn"; $("planNote").textContent = p.error; return; }
    S.plan = p; renderPlan(p); drawRings();
  }, 160);
}

function renderPlan(p) {
  const ladder = $("ladder");
  const ids = S.scale === 1 ? ["full", "light", "shell", "block", "far"] : ["mini", "far"];
  if (!p) { ladder.innerHTML = ids.map((t) => ladderRow(t, null, 0)).join(""); $("planNote").textContent = "pick a spot on the map to see the plan"; return; }
  const edges = {}; let prev = 0;
  for (const [tid, e] of p.rings) { edges[tid] = [prev, Math.min(e, p.half)]; prev = Math.min(e, p.half); }
  ladder.innerHTML = ids.map((t) => ladderRow(t, edges[t], (p.tiers[t] || {}).buildings || 0)).join("");
  $("detailBar").style.width = `${p.detail_pct}%`; $("detailPct").textContent = `${p.detail_pct}%`;
  const lb = $("loadBar"); lb.style.width = `${Math.min(100, p.load_pct)}%`;
  lb.className = "bar-fill load" + (p.load_pct > 100 ? " red" : p.load_pct > 85 ? " amber" : "");
  $("loadPct").textContent = `${p.load_pct}%`;
  const src = p.source === "real" ? `planned from ${p.n_buildings} real buildings` : "rough guess (a typical city block pattern): check the area for the real plan";
  const mem = `~${p.vram_gb} GB of graphics memory (lighting ${p.shadow_gb} GB) for a ${p.vram_cap_gb} GB budget, ~${p.ram_gb} GB RAM (an estimate, from costs measured in the game)`;
  const note = $("planNote");
  if (!p.fits) {
    note.className = "note warn";
    note.textContent = `too heavy for ${S.limits ? S.limits.targets[S.target] : S.target} even at the lowest detail: ${mem}. Make it smaller, pick a smaller scale (1:2 and up), or cap heights. ${src}.`;
  } else { note.className = "note"; note.textContent = `${mem}. ${src}.`; }
  ringSliders(ids, edges);
}

function ladderRow(tid, edge, n) {
  const t = S.tiers[tid] || { label: tid, what: "" };
  const has = edge && edge[1] > edge[0];
  const range = has ? (edge[0] === 0 ? `centre to ${fmtM(edge[1] * S.scale)}` : `${fmtM(edge[0] * S.scale)} to ${fmtM(edge[1] * S.scale)}`) : "none";
  return `<li class="${has ? "" : "none"}"><span class="sw" style="border-color:${TCOL[tid]};${tid === "full" && has ? `background:${TCOL[tid]}` : ""}"></span>
    <span class="name">${t.label}</span><span class="range">${range}${has ? ` · ${n}` : ""}</span><span class="what">${t.what}</span></li>`;
}

// optional: the user's own rings (edges from the centre, real metres shown)
function ringSliders(ids, edges) {
  const box = $("ringSliders");
  if (box.dataset.sig === ids.join() + S.half + S.scale && document.activeElement && box.contains(document.activeElement)) return;
  box.dataset.sig = ids.join() + S.half + S.scale;
  box.innerHTML = ids.slice(0, -1).map((t) => {
    const v = edges[t] ? edges[t][1] : 0;
    return `<div class="ring-slider"><span class="sw" style="border-color:${TCOL[t]}"></span><span>${(S.tiers[t] || {}).label || t}</span>
      <input type="range" min="0" max="${S.half}" step="${Math.max(1, Math.round(S.half / 100))}" value="${v}" data-t="${t}" aria-label="${t} ring edge"><output>${fmtM(v * S.scale)}</output></div>`;
  }).join("");
  for (const r of box.querySelectorAll("input")) r.oninput = () => {
    r.nextElementSibling.textContent = fmtM(+r.value * S.scale);
    const vals = [...box.querySelectorAll("input")].map((x) => [x.dataset.t, +x.value]);
    for (let i = 1; i < vals.length; i++) vals[i][1] = Math.max(vals[i][1], vals[i - 1][1]);
    S.rings = [...vals.filter((x) => x[1] > 0), [ids[ids.length - 1], S.half]];
    replan();
  };
}
$("autoRings").onclick = () => { S.rings = null; $("ringSliders").dataset.sig = ""; replan(); };

// ------------------------------------------------------------------ jobs
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}
function alertJob(msg) { $("job").hidden = false; $("jobKind").textContent = "can't start:"; $("jobStep").textContent = msg; }
$("jobHide").onclick = () => { $("job").hidden = true; };
$("jobStop").onclick = () => post("/api/cancel", {});
$("topStatus").onclick = () => { $("job").hidden = false; $("controls").scrollTo({ top: 0, behavior: "smooth" }); };
$("topStatus").title = "Show the job log";

function watch(done) {
  $("job").hidden = false; $("jobResult").innerHTML = "";
  const t = setInterval(async () => {
    const st = await (await fetch("/api/status")).json();
    $("jobKind").textContent = st.kind; $("jobStep").textContent = st.busy ? st.step : (st.error ? (/^stopped/.test(st.error) ? "" : "failed: ") + st.error : "done");
    $("jobStop").hidden = !st.busy;
    $("jobLog").textContent = st.log.join("\n"); $("jobLog").scrollTop = 1e9;
    const top = $("topStatus"); top.textContent = st.busy ? `${st.kind}: ${(st.step || "").slice(0, 48)}` : "idle"; top.classList.toggle("busy", !!st.busy);
    if (!st.busy) { clearInterval(t); showResult(st); done(st); }
  }, 1500);
}

function showResult(st) {
  const x = st.result || {};
  let html = "";
  if (st.kind === "export" && x.exported) {
    html = `<div class="done"><b>workshop folder ready</b> (${x.mb} MB)<code>${esc(x.exported)}</code>
      <ol><li>${S.mods ? "Press <b>install into teardown</b> under the map (the one-click button has done that already)." : "Copy the folder into <code>Documents\\Teardown\\mods</code> on the PC with Teardown."}</li>
      <li>Play it once. Look for real brand names and logos: none may be in it. Keep the credit line for the map data.</li>
      <li>Teardown &rsaquo; Mod Manager &rsaquo; Local files &rsaquo; the map &rsaquo; <b>Publish</b>.</li></ol>
      <p class="muted small">The tool never uploads anything; publishing is your button press.</p></div>`;
  } else if (st.kind === "pctest" && x.queued) {
    html = `<div class="done"><b>copied to the gaming PC and queued.</b> It runs when the PC is free
      (about 5 minutes a map). Frame rates, memory and in-game photos appear under the build.</div>`;
  }
  $("jobResult").innerHTML = html;
}

$("checkBtn").onclick = async () => {
  const asked = { half: S.half, scale: S.scale, shape: !!S.aoi };      // the slider can move while the check runs
  const r = await post("/api/check", { lat: S.lat, lon: S.lon, half: S.half, scale: S.scale });
  if (r.error || r.busy) { alertJob(r.error || "another job is running"); return; }
  $("checkOut").innerHTML = "";                                        // no old verdict next to a running check
  watch((st) => showCheck(st, asked));
};

// pin buildings to full detail: outlines appear once the area is checked; click to pin or unpin
const pinLayer = L.geoJSON(null, {
  style: (f) => S.pins.includes(f.properties.id) ? { color: "#FF4538", weight: 2, fillColor: "#FF4538", fillOpacity: 0.55 }
    : { color: "#8E939C", weight: 1, fillOpacity: 0.05 },
  onEachFeature: (f, layer) => layer.on("click", (e) => {
    L.DomEvent.stopPropagation(e);
    const id = f.properties.id; const i = S.pins.indexOf(id);
    if (i >= 0) S.pins.splice(i, 1); else S.pins.push(id);
    pinLayer.resetStyle(layer); $("pinCount").textContent = S.pins.length ? `${S.pins.length} pinned` : ""; replan();
  }),
}).addTo(map);
async function loadFootprints() {
  pinLayer.clearLayers();
  if (S.lat === null || S.scale !== 1) return;              // pins only matter at 1:1 (miniatures have no interiors)
  const fc = await post("/api/footprints", { lat: S.lat, lon: S.lon, half: S.half, scale: S.scale });
  if (fc.features && fc.features.length) pinLayer.addData(fc);
}

// "poor" = hardly any buildings in the area: say what to do about it
function poorAdvice(x, asked) {
  const other = x.buildings ? "" : " Or pick another spot, with buildings on it.";
  if (asked.shape) return "Draw a bigger shape, then check again." + other;
  const max = S.limits.max_side_m, now = asked.half * 2, next = Math.min(max, Math.max(300, Math.ceil(now * 2 / 20) * 20));
  if (now >= max) return "This is the biggest map size. Pick a spot with more buildings, then check again.";
  return `Make the map bigger: drag <b>map size</b> up from ${fmtM(now)} to about ${fmtM(next)}, then check again.${other}`;
}

function showCheck(st, asked) {
  const x = st.result; if (!x) { $("checkOut").innerHTML = `<p class="err">${esc(st.error || "no result")}</p>`; return; }
  $("checkOut").innerHTML = `<p><span class="verdict ${esc(x.verdict)}">${esc(x.verdict)}</span>${esc(x.why)}${x.verdict === "poor" ? " " + poorAdvice(x, asked) : ""}</p>
    <div class="stats"><span>buildings</span><b>${x.buildings}</b><span>with real height</span><b>${x.with_height}</b>
    <span>whole-block outlines</span><b>${x.big_outlines}</b><span>median footprint</span><b>${x.median_m2} m²</b><span>road pieces</span><b>${x.roads}</b></div>
    <img class="prev" alt="Plan of the fetched buildings and roads" src="/img/data/${x.slug}/plan.png?${Date.now()}">
    <p class="muted small">Click a building outline on the map to pin it to full detail (landmarks, your favourite spots). <b id="pinCount"></b></p>`;
  replan(); loadFootprints();
}

function buildOpts() {
  const num = (id) => +$(id).value, chk = (id) => $(id).checked;
  const opts = { name: $("mapName").value, title: $("title").value, author: $("author").value, profile: "custom", weather: $("weather").value,
    cars: num("cars"), height_cap: num("height_cap"), seed: num("seed"), target: S.target, scale: S.scale, vexag: S.vexag,
    war: num("war") / 100, season: $("season").value, hills: $("hills").value, pins: S.pins, aoi: S.aoi, richness: S.rich,
    rings: S.rings || (S.plan && S.plan.rings) || null,
    interior_floors: num("interior_floors"), interior_sparse: num("interior_sparse"), wall_vox: num("wall_vox"),
    tower_slab_every: num("tower_slab_every"), furniture_total: num("furniture_total"), lights_total: num("lights_total") };
  for (const k of ["water", "real_materials", "business_interiors", "lamps", "trees", "props", "markings", "crosswalks", "street_life", "gardens", "roadworks", "sounds", "backdrop", "skyline", "railway"]) opts[k] = chk(k);
  return opts;
}

$("buildBtn").onclick = async () => {
  const opts = buildOpts();
  const r = await post("/api/build", { lat: S.lat, lon: S.lon, half: S.half, opts });
  if (r.error || r.busy) { alertJob(r.error || "another job is running"); return; }
  watch(() => loadBuilds());
};

// ------------------------------------------------------------------ one click: check, a size that works, build, export, into Teardown
async function job(url, body) {
  const r = await post(url, body);
  if (r.error || r.busy) throw new Error(r.error || "another job is running");
  const st = await new Promise((ok) => watch(ok));
  if (st.error) throw new Error(st.error);
  return st.result || {};
}
$("makeBtn").onclick = async () => {
  const say = (t, bad) => { $("makeNote").className = bad ? "note warn" : "note"; $("makeNote").textContent = t; };
  const btn = $("makeBtn"); btn.disabled = true;
  try {
    if (!$("mapName").value) namePlace("");
    let x;
    for (let turn = 0; ; turn++) {
      say(`1 of 4: looking at the map data, ${fmtM(S.half * 2)} wide. The first time for a place this takes one to three minutes...`);
      const asked = { half: S.half, scale: S.scale, shape: !!S.aoi };
      x = await job("/api/check", { lat: S.lat, lon: S.lon, half: S.half, scale: S.scale });
      showCheck({ result: x }, asked);
      if (x.verdict !== "poor" || S.aoi || S.half * 2 >= S.limits.max_side_m || turn >= 2) break;
      S.half = Math.min(S.limits.max_side_m / 2, Math.ceil(S.half * 1.6 / 10) * 10); S.rings = null;      // hardly any houses: a wider look
      $("size").value = S.half * 2; sizeLabels(); fitView();
    }
    if (!x.buildings) { say("There are no buildings in the free map data here, so there is nothing to build. Pick another spot.", true); return; }
    say("2 of 4: building the map, one to five minutes...");
    let b;
    for (let turn = 0; ; turn++) {
      try { b = await job("/api/build", { lat: S.lat, lon: S.lon, half: S.half, opts: { ...buildOpts(), rings: S.rings } }); break; } catch (e) {
        if (!/^Too heavy/.test(e.message) || S.aoi || turn >= 2) throw e;
        S.half = Math.round(S.half * 0.75 / 10) * 10; S.rings = null; $("size").value = S.half * 2; sizeLabels(); fitView(); replan();
        say(`2 of 4: too much for this kind of PC, trying ${fmtM(S.half * 2)}...`);
      }
    }
    await loadBuilds();
    say("3 of 4: packing it...");
    await job("/api/export", { name: b.name });
    if (!S.mods) { say("Done. Teardown was not found on this computer: the finished folder is in the exports folder of this tool."); return; }
    say("4 of 4: putting it into Teardown...");
    const r = await post("/api/install", { name: b.name });
    if (r.error) throw new Error(r.error);
    say(`Done. Start Teardown, open Mod Manager, then Local files, and play "${$("title").value}".` + (x.verdict === "poor" ? " There are few buildings here, so it is a quiet map." : ""));
  } catch (e) { say(/^stopped/.test(e.message) ? "S" + e.message.slice(1) + "." : `Stopped: ${e.message}`, true); } finally { btn.disabled = false; }
};

// ------------------------------------------------------------------ series: several maps, one button, matching names
const SERIES = [];
function renderSeries() {
  $("seriesList").innerHTML = SERIES.map((it, i) => `<li><span>${String(i + 1).padStart(2, "0")} · ${esc(it.opts.title)}</span>
    <span class="meta">${fmtM(it.half * 2)}${it.opts.scale > 1 ? ` · 1:${it.opts.scale}` : ""}${it.opts.war ? ` · war ${Math.round(it.opts.war * 100)}%` : ""} · ${it.opts.season}</span>
    <button class="linkish" data-i="${i}" aria-label="Remove ${esc(it.opts.title)}">remove</button></li>`).join("");
  for (const b of $("seriesList").querySelectorAll("button")) b.onclick = () => { SERIES.splice(+b.dataset.i, 1); renderSeries(); };
  $("seriesBuild").disabled = !SERIES.length;
}
$("seriesAdd").onclick = () => {
  if (S.lat === null) return;
  SERIES.push({ lat: S.lat, lon: S.lon, half: S.half, opts: buildOpts() });
  renderSeries();
};
$("seriesBuild").onclick = async () => {
  const r = await post("/api/series", { name: $("seriesName").value, items: SERIES });
  if (r.error || r.busy) { alertJob(r.error || "another job is running"); return; }
  watch(() => loadBuilds());
};

// ------------------------------------------------------------------ builds
async function loadBuilds() {
  const r = await (await fetch("/api/builds")).json();
  const box = $("builds"); box.innerHTML = r.builds.length ? "" : "<p class='muted small'>no builds yet</p>";
  for (const b of r.builds) {
    const s = b.stats || {};
    const div = document.createElement("div"); div.className = "build";
    let tests = "";
    const runs = b.tests || [];
    for (const t of runs.slice(0, 1)) {   // newest run only; older runs stay on disk
      const rows = (t.viewpoints || []).map((v) => `<tr><td>${esc(v.name)}</td><td class="num">${v.fps.toFixed(0)} fps</td><td class="num">${v.worst_ms} ms worst</td></tr>`).join("");
      const when = t.run.split("-").slice(-2).join(" ").replace(/^(\d{4})(\d\d)(\d\d) (\d\d)(\d\d)\d\d$/, "$1-$2-$3 $4:$5");
      tests += `<div class="test"><b>in-game test, ${when}</b><span class="meta">${t.load_s ? `loads in ${t.load_s} s · ` : ""}${t.ram_max_mb ? `RAM ${t.ram_max_mb} MB · VRAM ${t.vram_max_mb} MB` : ""}</span>
        ${rows ? `<table class="fps">${rows}</table>` : `<pre>${esc((t.log_tail || []).join("\n"))}</pre>`}
        <div class="shots">${(t.shots || []).map((s2) => `<img loading="lazy" alt="In-game screenshot ${s2}" src="/img/test/${t.run}/${s2}">`).join("")}</div>
        ${runs.length > 1 ? `<span class="meta">${runs.length - 1} earlier run(s) kept in research/bench</span>` : ""}</div>`;
    }
    const tiers = (s.tiers || {});
    const tb = Object.entries(tiers).filter(([, v]) => v.buildings).map(([k, v]) => `<span title="${k}: ${v.buildings} buildings" style="flex:${v.buildings};background:${TCOL[k]}"></span>`).join("");
    const w = b.weight && b.weight.vram_gb && b.weight.pieces_k ? `${b.weight.vram_gb} GB of graphics memory, loads in about ${b.weight.load_s + 10} s` : b.plan ? `~${b.plan.vram_gb} GB graphics memory (budget ${b.plan.vram_cap_gb} GB, estimate)` : (b.weight ? `~${b.weight.voxels_m}M voxels` : "");
    div.innerHTML = `<h3><span>${esc(b.name.replace("tdmaps_", ""))}${b.scale && b.scale > 1 ? ` · 1:${b.scale}` : ""}</span><span class="row">
        ${S.pcTest ? `<button class="btn small" data-n="${esc(b.name)}" data-a="pctest">test on pc</button>` : ""}<button class="btn small" data-n="${esc(b.name)}" data-a="export">export for workshop</button>${S.mods ? `<button class="btn small" data-n="${esc(b.name)}" data-a="install">install into teardown</button>` : ""}<button class="btn small" data-n="${esc(b.name)}" data-a="delete">delete</button></span></h3>
      <div class="meta">${esc(b.built)} · ${s.buildings || "?"} buildings · ${s.floors || 0} floors · ${s.windows || 0} windows · ${s.furniture || 0} furniture · ~${Math.round((s.voxels || 0) / 1e6)}M voxels${w ? " · " + w : ""}</div>
      ${tb ? `<div class="tierbar" aria-label="buildings per detail tier">${tb}</div>` : ""}
      <img class="prev" alt="Aerial preview of the build" src="/img/build/${b.name}/aerial.png?${Date.now()}">${tests}`;
    for (const btn of div.querySelectorAll("button")) btn.onclick = async (e) => {
      if (e.target.dataset.a === "delete") {
        if (!confirm(`Delete ${e.target.dataset.n} and its export from this computer? This can't be undone. (Copies already in Teardown's mods folder stay.)`)) return;
        const r4 = await post("/api/delete", { name: e.target.dataset.n });
        if (r4.error) { alertJob(r4.error); return; }
        loadBuilds();
        return;
      }
      if (e.target.dataset.a === "install") {
        const r3 = await post("/api/install", { name: e.target.dataset.n });
        alertJob(r3.error || `installed: ${esc(r3.installed)}. In Teardown: Mod Manager > Local files.`);
        $("jobKind").textContent = r3.error ? "can't install:" : "done:";
        return;
      }
      const r2 = await post(e.target.dataset.a === "export" ? "/api/export" : "/api/pctest", { name: e.target.dataset.n });
      if (r2.error || r2.busy) { alertJob(r2.error || "another job is running"); return; }
      watch(() => loadBuilds());
    };
    box.appendChild(div);
  }
}

// ------------------------------------------------------------------ first-run setup
async function checkSetup() {
  const s = await (await fetch("/api/setup")).json();
  S.mods = s.mods_dir; S.pcTest = s.pc_test; $("pcTestHead").hidden = !s.pc_test;
  $("setupCard").hidden = s.catalog > 0;
  $("repaired").hidden = !(s.repaired || []).length;
  $("repaired").textContent = `Fixed: your tools, modded ones too, and the spawn menu now work in the towns you already made (${(s.repaired || []).join(", ")}).`;
  $("setupFound").textContent = s.teardown ? `found: ${s.teardown}` : "Teardown not found automatically";
}
$("setupScan").onclick = async () => {
  $("setupMsg").textContent = "reading the built-in parts...";
  const r = await post("/api/setup/scan", { path: $("setupPath").value.trim() });
  $("setupMsg").className = r.error ? "note warn" : "note";
  $("setupMsg").textContent = r.error || `${r.catalog} built-in parts found in ${r.teardown}. Ready.`;
  if (!r.error) setTimeout(checkSetup, 1500);
};

// ------------------------------------------------------------------ data and licences, report a problem
for (const b of document.querySelectorAll("dialog [data-close]")) b.onclick = () => b.closest("dialog").close();
$("aboutBtn").onclick = async () => { const r = await (await fetch("/api/about")).json(); $("aboutText").textContent = r.text; $("about").showModal(); };
$("reportBtn").onclick = () => { $("reportMsg").textContent = ""; $("report").showModal(); };
$("reportMake").onclick = async () => {
  const r = await post("/api/report", { text: $("reportText").value });
  $("reportMsg").className = r.error ? "note warn" : "note";
  $("reportMsg").textContent = r.error || `Made ${r.file} (${r.kb} KB), its folder is open. ${r.where ? `Send it here: ${r.where}` : "Send it where you got this tool from."}`;
};

// ------------------------------------------------------------------ start
(async () => {
  await checkSetup();
  S.limits = await (await fetch("/api/limits")).json();
  for (const t of S.limits.tiers) S.tiers[t.id] = t;
  $("size").max = S.limits.max_side_m; $("maxLbl").textContent = `tool limit ${fmtM(S.limits.max_side_m)}`;
  cardCheck(S.limits.card); sizeLabels(); renderPlan(null); loadBuilds();
  setInterval(loadBuilds, 60000);
})();
