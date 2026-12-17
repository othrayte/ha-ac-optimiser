// AC Optimiser — model report panel.
// A diagnostic view of what the thermal model has learned about each room. No build step and no
// dependencies: plain SVG drawn from `ac_optimiser/model_report` (fetched over the viewer's own
// websocket connection). Colours: rooms use a validated categorical trio (violet, aqua, yellow),
// modes use the HA climate state colours, everything else follows the active theme.

const ROOM_LIGHT = ["#6a4ce2", "#00b894", "#f2a600"];
const ROOM_DARK = ["#9887ef", "#00a888", "#d28e05"];
const OTHER = "var(--secondary-text-color)";
const MODE = {
  off: "var(--secondary-text-color)",
  heat: "var(--state-climate-heat-color, #ff8100)",
  cool: "var(--state-climate-cool-color, #2b9af9)",
};
const NS = "http://www.w3.org/2000/svg";
const SUNNY = 0.35; // average daytime sun on a clear day, on the model's 0..1 sun scale

const css = `
  :host { display: block; background: var(--primary-background-color); min-height: 100%; color: var(--primary-text-color); }
  .toolbar { display: flex; align-items: center; gap: 8px; height: var(--header-height, 56px); padding: 0 12px;
    background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff);
    border-bottom: var(--app-header-border-bottom, none); font-size: 20px; }
  .wrap { max-width: 1180px; margin: 0 auto; padding: 16px; box-sizing: border-box; }
  .intro { color: var(--secondary-text-color); margin: 0 0 12px; font-size: 14px; }
  .status { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
  .chip { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; padding: 4px 10px; border-radius: 999px;
    background: var(--card-background-color); border: 1px solid var(--divider-color); }
  .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 520px), 1fr)); gap: 16px; }
  .card { background: var(--ha-card-background, var(--card-background-color)); border-radius: var(--ha-card-border-radius, 12px);
    border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color)); padding: 16px; min-width: 0; }
  .card.wide { grid-column: 1 / -1; }
  .kicker { font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: var(--secondary-text-color); }
  h2 { font-size: 17px; font-weight: 500; margin: 2px 0 2px; }
  .q { font-size: 13px; color: var(--secondary-text-color); margin: 0 0 10px; }
  .says { font-size: 13.5px; line-height: 1.5; margin: 10px 0 0; }
  .says b { font-weight: 600; }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 12.5px; color: var(--secondary-text-color); margin-top: 6px; }
  .sw { display: inline-block; width: 12px; height: 3px; border-radius: 2px; vertical-align: middle; margin-right: 6px; }
  .controls { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 8px; font-size: 13px; color: var(--secondary-text-color); }
  select { font: inherit; color: var(--primary-text-color); background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 6px; padding: 2px 6px; }
  svg { display: block; width: 100%; height: auto; overflow: visible; margin: 0 auto; }
  .scroll { overflow-x: auto; }
  .scroll svg { min-width: 680px; }
  .multi { display: flex; flex-wrap: wrap; justify-content: space-around; gap: 8px; }
  .multi svg { flex: 1 1 300px; }
  svg text { font-family: inherit; fill: var(--secondary-text-color); font-size: 11px; }
  svg .lbl { fill: var(--primary-text-color); font-size: 12px; }
  .learning { font-size: 12px; padding: 1px 8px; border-radius: 999px; background: var(--secondary-background-color);
    color: var(--secondary-text-color); margin-left: 6px; }
  .empty { padding: 32px 0; text-align: center; color: var(--secondary-text-color); }
  .foot { font-size: 12.5px; color: var(--secondary-text-color); margin-top: 16px; line-height: 1.5; }
`;

function el(parent, tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  parent.appendChild(e);
  return e;
}
const tip = (node, text) => { el(node, "title", {}, text); return node; };
const path = (pts) => pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join("");
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const f1 = (v) => (Math.round(v * 10) / 10).toFixed(1);
const sign = (v, d = 1) => (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(d);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function axes(svg, box, xt, yt, xl, yl) {
  const { x0, y0, x1, y1 } = box;
  yt.forEach(([label, y]) => {
    el(svg, "line", { x1: x0, x2: x1, y1: y, y2: y, stroke: "var(--divider-color)", "stroke-opacity": 0.6 });
    el(svg, "text", { x: x0 - 6, y: y + 4, "text-anchor": "end" }, label);
  });
  el(svg, "line", { x1: x0, x2: x1, y1: y1, y2: y1, stroke: "var(--divider-color)" });
  xt.forEach(([label, x]) => el(svg, "text", { x, y: y1 + 15, "text-anchor": "middle" }, label));
  if (xl) el(svg, "text", { x: (x0 + x1) / 2, y: y1 + 31, "text-anchor": "middle" }, xl);
  if (yl) el(svg, "text", { x: x0 - 30, y: y0 - 8 }, yl);
}

class AcOptimiserReport extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._error = null;
    this._entry = 0;
    this._drift = { outdoor: 10, start: 21, sun: SUNNY };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._load();
      this._timer = setInterval(() => this._load(), 5 * 60 * 1000);
    }
    if (this._menu) { this._menu.hass = hass; }
  }
  set narrow(v) { this._narrow = v; if (this._menu) this._menu.narrow = v; }
  set panel(_) {}
  disconnectedCallback() { clearInterval(this._timer); }

  async _load() {
    try {
      this._data = await this._hass.callWS({ type: "ac_optimiser/model_report" });
      this._error = null;
    } catch (err) {
      this._error = err && err.message ? err.message : String(err);
    }
    this._render();
  }

  _colors() {
    return this._hass && this._hass.themes && this._hass.themes.darkMode ? ROOM_DARK : ROOM_LIGHT;
  }
  _roomColor(i) { return i < 3 ? this._colors()[i] : OTHER; }

  _render() {
    const root = this.shadowRoot;
    root.innerHTML = `<style>${css}</style>`;
    const bar = document.createElement("div");
    bar.className = "toolbar";
    try {
      this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      bar.appendChild(this._menu);
    } catch (_) { /* older frontends: no menu button */ }
    const title = document.createElement("div");
    title.textContent = "AC Optimiser · model report";
    bar.appendChild(title);
    root.appendChild(bar);

    const wrap = document.createElement("div");
    wrap.className = "wrap";
    root.appendChild(wrap);
    if (this._error) { wrap.innerHTML = `<div class="empty">Couldn't load the report: ${esc(this._error)}</div>`; return; }
    if (!this._data) { wrap.innerHTML = `<div class="empty">Loading…</div>`; return; }
    const entries = this._data.entries || [];
    if (!entries.length) { wrap.innerHTML = `<div class="empty">No AC Optimiser is set up.</div>`; return; }
    const entry = entries[Math.min(this._entry, entries.length - 1)];

    if (entries.length > 1) {
      const pick = document.createElement("div");
      pick.className = "controls";
      pick.innerHTML = `Optimiser <select>${entries.map((e, i) => `<option value="${i}" ${i === this._entry ? "selected" : ""}>${esc(e.title)}</option>`).join("")}</select>`;
      pick.querySelector("select").addEventListener("change", (ev) => { this._entry = Number(ev.target.value); this._render(); });
      wrap.appendChild(pick);
    }

    const intro = document.createElement("p");
    intro.className = "intro";
    intro.textContent = "What the optimiser has learned about each room: how outside, sun, the AC and the other rooms move its temperature. Rebuilt from the live model every time you open this page.";
    wrap.appendChild(intro);

    const zones = entry.zones.map((z, i) => ({ ...z, color: this._roomColor(i) }));
    const need = entry.confident_samples;
    const status = document.createElement("div");
    status.className = "status";
    status.innerHTML = zones.map((z) => {
      const count = z.confident ? `${z.samples} samples` : `${z.samples}/${need} samples`;
      const state = z.confident ? "ready" : z.samples < need ? `learning · ${Math.round((need - z.samples) / 2)} h of data to go` : "learning · predictions not accurate enough yet";
      return `<span class="chip"><i class="dot" style="background:${z.color}"></i>${esc(z.name)} · ${count} · ${state}</span>`;
    }).join("");
    wrap.appendChild(status);

    const grid = document.createElement("div");
    grid.className = "grid";
    wrap.appendChild(grid);
    const any = zones.some((z) => z.samples > 0);
    this._cardModel(grid, zones);
    this._cardBalance(grid, zones, any);
    this._cardDrift(grid, zones, any);
    this._cardAc(grid, zones, any, entry);
    this._cardHead(grid, zones);
    this._cardTrust(grid, zones);

    const foot = document.createElement("div");
    foot.className = "foot";
    foot.innerHTML = `The model, per room: <i>rate of change = k<sub>out</sub>·(outside − room) + k<sub>sun</sub>·sun + k<sub>zone</sub>·(other rooms − room) + k<sub>heat</sub>·heating + k<sub>cool</sub>·cooling + the same for the half hour before + internal gains</i>, fitted every 30 minutes. Heating and cooling count whether the head was running, not its power. It is trusted once its error is under ${Math.round((entry.skill_needed || 0.7) * 100)}% of the error of assuming the temperature stays the same, with the AC off and while running. Values marked <span class="learning">learning</span> come from a model that isn't trusted yet and will move. AC Optimiser ${esc(entry.version)}.`;
    wrap.appendChild(foot);
  }

  _card(grid, { kicker, title, q, wide }) {
    const c = document.createElement("div");
    c.className = "card" + (wide ? " wide" : "");
    c.innerHTML = `<div class="kicker">${kicker}</div><h2>${title}</h2>${q ? `<p class="q">${q}</p>` : ""}`;
    grid.appendChild(c);
    return c;
  }
  _says(card, html) { const p = document.createElement("p"); p.className = "says"; p.innerHTML = html; card.appendChild(p); }
  _legend(card, items) {
    const d = document.createElement("div");
    d.className = "legend";
    d.innerHTML = items.map(([c, t, dash]) => `<span><i class="sw" style="background:${c};${dash ? "background:repeating-linear-gradient(90deg," + c + " 0 4px,transparent 4px 7px)" : ""}"></i>${esc(t)}</span>`).join("");
    card.appendChild(d);
  }
  _empty(card, text) { const d = document.createElement("div"); d.className = "empty"; d.textContent = text; card.appendChild(d); }
  _svg(card, w, h) { return el(card, "svg", { viewBox: `0 0 ${w} ${h}`, role: "img", style: `max-width:${w}px` }); }
  _learningTag(z) { return z.confident ? "" : ` <span class="learning">learning</span>`; }

  // 1 · The model as a diagram ---------------------------------------------------------------------
  _cardModel(grid, zones) {
    const card = this._card(grid, { kicker: "1 · The model", title: "What moves each room's temperature", q: "Each arrow is one thing the model has learned. Thicker means a stronger effect.", wide: true });
    if (!zones.some((z) => z.samples > 0)) { this._empty(card, "Nothing learned yet. This fills in after the first few hours of data."); return; }
    const n = zones.length;
    const rowH = 118, boxH = 74, H = Math.max(250, n * rowH + 20), W = 900;
    const holder = document.createElement("div");
    holder.className = "scroll";
    card.appendChild(holder);
    const s = el(holder, "svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
    const defs = el(s, "defs");
    const mk = el(defs, "marker", { id: "ah", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 9, markerHeight: 9, markerUnits: "userSpaceOnUse", orient: "auto-start-reverse" });
    el(mk, "path", { d: "M0,0 L10,5 L0,10 z", fill: "var(--secondary-text-color)" });
    const box = (x, y, w, h, t, subs, stroke) => {
      el(s, "rect", { x, y, width: w, height: h, rx: 10, fill: "var(--secondary-background-color)", stroke: stroke || "var(--divider-color)", "stroke-width": stroke ? 2 : 1 });
      const top = y + h / 2 - (subs.length * 16) / 2 + 4;
      el(s, "text", { x: x + w / 2, y: top, "text-anchor": "middle", class: "lbl" }, t);
      subs.forEach((sub, i) => el(s, "text", { x: x + w / 2, y: top + 17 * (i + 1), "text-anchor": "middle" }, sub));
    };
    const arrow = (x1, y1, x2, y2, w, color, dashed, tipText) => {
      const g = el(s, "g");
      el(g, "line", { x1, y1, x2, y2, stroke: color, "stroke-width": clamp(w, 1.5, 9), "stroke-linecap": "round", "marker-end": "url(#ah)", "stroke-dasharray": dashed ? "6 5" : null });
      el(g, "line", { x1, y1, x2, y2, stroke: "transparent", "stroke-width": 14 });
      tip(g, tipText);
    };
    const roomX = 260, roomW = 330, mid = (i) => 20 + i * rowH + boxH / 2 + (H - 20 - n * rowH) / 2 + (rowH - boxH) / 2;
    box(20, H / 2 - 30, 130, 60, "Outside", ["weather"]);
    zones.forEach((z, i) => {
      const k = z.theta;
      const hold = k.k_out > 0.005 ? `loses ${Math.round(k.k_out * 100)}%/h of the gap to outside (~${Math.round(1 / k.k_out)} h)` : "barely loses heat to outside";
      box(roomX, mid(i) - boxH / 2, roomW, boxH, z.name + (z.confident ? "" : " (learning)"),
        [hold, `sun ${sign(k.k_sun)} · heat ${sign(z.steady.heat)} · cool ${sign(z.steady.cool)} running · gains ${sign(k.bias, 2)}`], z.color);
      arrow(150, H / 2, roomX - 4, mid(i), 1.5 + k.k_out * 25, "var(--secondary-text-color)", !z.confident,
        `${z.name}: each hour it closes ${Math.round(k.k_out * 100)}% of the gap to the outside temperature (time constant ${f1(1 / Math.max(k.k_out, 1e-3))} h)`);
    });
    const srcX = 720, srcW = 160;
    const srcs = [["Sun", "full sun"], ["AC heads", "while running"], ["People & appliances", "always on"]];
    const srcY = (j) => (H / (srcs.length + 1)) * (j + 1);
    srcs.forEach(([t, sub], j) => box(srcX, srcY(j) - 22, srcW, 44, t, [sub]));
    const rx = roomX + roomW + 4;
    zones.forEach((z, i) => {
      const k = z.theta, y = mid(i), dashed = !z.confident;
      arrow(srcX, srcY(0), rx, y - 18, 1.5 + k.k_sun * 5, "var(--state-sun-color, #f2a600)", dashed, `${z.name}: full sun warms it ${sign(k.k_sun)} °C/h`);
      arrow(srcX, srcY(1), rx, y, 1.5 + Math.abs(z.steady.cool) * 1.5, MODE.cool, dashed,
        `${z.name}: a running head heats ${sign(z.steady.heat)} °C/h or cools ${sign(z.steady.cool)} °C/h (more in its first half hour; the room rebounds after it stops)`);
      arrow(srcX, srcY(2), rx, y + 18, 1.5 + Math.abs(k.bias) * 6, "var(--secondary-text-color)", dashed,
        `${z.name}: internal gains ${sign(k.bias, 2)} °C/h, enough to sit ${f1(k.bias / Math.max(k.k_out, 1e-3))} °C above outside on their own`);
    });
    if (n === 2) {
      const [a, b] = zones, xa = roomX + 90, xb = roomX + roomW - 90, y0 = mid(0) + boxH / 2 + 2, y1 = mid(1) - boxH / 2 - 2;
      if (b.theta.k_zone >= 0.005) {
        arrow(xa, y0, xa, y1 - 2, 1.5 + b.theta.k_zone * 40, b.color, !b.confident, `${b.name} takes ${Math.round(b.theta.k_zone * 100)}%/h of the gap to ${a.name}`);
        el(s, "text", { x: xa + 10, y: (y0 + y1) / 2 + 4 }, `${b.name} takes ${Math.round(b.theta.k_zone * 100)}%/h of the gap`);
      }
      if (a.theta.k_zone >= 0.005) {
        arrow(xb, y1, xb, y0 + 2, 1.5 + a.theta.k_zone * 40, a.color, !a.confident, `${a.name} takes ${Math.round(a.theta.k_zone * 100)}%/h of the gap to ${b.name}`);
        el(s, "text", { x: xb - 10, y: (y0 + y1) / 2 + 4, "text-anchor": "end" }, `${a.name} takes ${Math.round(a.theta.k_zone * 100)}%/h`);
      }
    }
    const lines = [];
    const bySun = [...zones].sort((p, q) => q.theta.k_sun - p.theta.k_sun);
    if (n > 1 && bySun[1].theta.k_sun > 0.05) lines.push(`<b>The sun matters ${f1(bySun[0].theta.k_sun / bySun[1].theta.k_sun)}× as much in the ${esc(bySun[0].name.toLowerCase())}</b> as in the ${esc(bySun[1].name.toLowerCase())}.`);
    if (n === 2) {
      const [a, b] = zones;
      const big = a.theta.k_zone > b.theta.k_zone ? [a, b] : [b, a];
      if (big[0].theta.k_zone > 3 * Math.max(big[1].theta.k_zone, 0.003)) lines.push(`<b>The ${esc(big[0].name.toLowerCase())} borrows heat from the ${esc(big[1].name.toLowerCase())}</b>, not the other way round.`);
    }
    const gains = zones.map((z) => `${esc(z.name)} ${f1(z.theta.bias / Math.max(z.theta.k_out, 1e-3))} °C`).join(", ");
    lines.push(`People and appliances alone keep each room above outside: ${gains}.`);
    this._says(card, lines.join(" "));
  }

  // 2 · Balance point ---------------------------------------------------------------------------------
  _cardBalance(grid, zones, any) {
    const card = this._card(grid, { kicker: "2 · Balance point", title: "Where each room settles with the AC off", q: "If the weather held steady, the temperature each room would end up at." });
    if (!any) { this._empty(card, "Needs some learned data first."); return; }
    const W = 520, H = 250, b = { x0: 52, y0: 20, x1: 505, y1: 205 };
    const s = this._svg(card, W, H);
    const X = (t) => b.x0 + (t / 40) * (b.x1 - b.x0), Y = (v) => b.y1 - ((v - 0) / 50) * (b.y1 - b.y0);
    const bands = [];
    zones.forEach((z) => { if (z.band && !bands.some((x) => x.low === z.band.low && x.high === z.band.high)) bands.push(z.band); });
    bands.forEach((bd) => el(s, "rect", { x: b.x0, y: Y(bd.high), width: b.x1 - b.x0, height: Y(bd.low) - Y(bd.high), fill: "var(--success-color, #43a047)", "fill-opacity": 0.12 }));
    if (bands.length) el(s, "text", { x: b.x1 - 4, y: Y(bands[0].high) - 4, "text-anchor": "end" }, `comfort band now ${bands.map((x) => `${f1(x.low)}–${f1(x.high)}`).join(", ")} °C`);
    axes(s, b, [0, 10, 20, 30, 40].map((v) => [`${v}°`, X(v)]), [0, 10, 20, 30, 40, 50].map((v) => [`${v}°`, Y(v)]), "outside temperature", "room settles at");
    const says = [];
    zones.forEach((z) => {
      if (z.samples === 0) return;
      const k = z.theta, kout = Math.max(k.k_out, 0.005);
      [[0, null], [SUNNY, "6 5"]].forEach(([sun, dash]) => {
        const off = (k.bias + k.k_sun * sun) / kout;
        const pts = [];
        for (let t = 0; t <= 40; t += 1) { const v = t + off; if (v >= 0 && v <= 50) pts.push([X(t), Y(v)]); }
        if (pts.length > 1) tip(el(s, "path", { d: path(pts), fill: "none", stroke: z.color, "stroke-width": 2.5, "stroke-linecap": "round", "stroke-dasharray": dash }),
          `${z.name}, ${sun ? "sunny day" : "night"}: settles ${f1(off)} °C above outside`);
      });
      if (z.band) {
        const off = k.bias / kout;
        says.push(`${esc(z.name)}: ${f1(z.band.low - off)}–${f1(z.band.high - off)} °C outside`);
      }
    });
    this._legend(card, [...zones.map((z) => [z.color, z.name]), ["var(--secondary-text-color)", "solid = night", false], ["var(--secondary-text-color)", "dashed = sunny day", true]]);
    if (says.length) this._says(card, `Where a line crosses the shaded band, <b>no AC is needed</b>. At night that's when it's ${says.join("; ")}.`);
  }

  // 3 · Drift ------------------------------------------------------------------------------------------
  _cardDrift(grid, zones, any) {
    const card = this._card(grid, { kicker: "3 · Drift", title: "How fast a room drifts with the AC off", q: "Pick the conditions; the curves are the model's prediction." });
    if (!any) { this._empty(card, "Needs some learned data first."); return; }
    const ctl = document.createElement("div");
    ctl.className = "controls";
    const opt = (vals, cur, fmt) => vals.map((v) => `<option value="${v}" ${v === cur ? "selected" : ""}>${fmt(v)}</option>`).join("");
    ctl.innerHTML = `<label>Start <select data-k="start">${opt([16, 18, 19, 20, 21, 22, 23, 24, 26, 28], this._drift.start, (v) => v + " °C")}</select></label>
      <label>Outside <select data-k="outdoor">${opt([0, 5, 10, 15, 20, 25, 30, 35, 40], this._drift.outdoor, (v) => v + " °C")}</select></label>
      <label>Sun <select data-k="sun">${opt([0, SUNNY, 1], this._drift.sun, (v) => (v === 0 ? "night" : v === 1 ? "full sun" : "sunny day"))}</select></label>`;
    ctl.querySelectorAll("select").forEach((sel) => sel.addEventListener("change", (ev) => { this._drift[ev.target.dataset.k] = Number(ev.target.value); this._render(); }));
    card.appendChild(ctl);
    const { start, outdoor, sun } = this._drift;
    const series = zones.filter((z) => z.samples > 0).map((z) => {
      const k = z.theta, kout = Math.max(k.k_out, 0.005);
      const eq = outdoor + (k.bias + k.k_sun * sun) / kout;
      const at = (h) => eq + (start - eq) * Math.exp(-kout * h);
      return { z, at };
    });
    const vals = series.flatMap(({ at }) => [0, 3, 6, 12].map(at));
    let lo = Math.floor(Math.min(...vals, start) - 0.5), hi = Math.ceil(Math.max(...vals, start) + 0.5);
    if (hi - lo < 4) { lo -= 2; hi += 2; }
    const W = 520, H = 240, b = { x0: 52, y0: 20, x1: 505, y1: 195 };
    const s = this._svg(card, W, H);
    const X = (h) => b.x0 + (h / 12) * (b.x1 - b.x0), Y = (v) => b.y1 - ((v - lo) / (hi - lo)) * (b.y1 - b.y0);
    const step = Math.max(1, Math.round((hi - lo) / 5));
    const yt = []; for (let v = Math.ceil(lo); v <= hi; v += step) yt.push([`${v}°`, Y(v)]);
    axes(s, b, [0, 3, 6, 9, 12].map((h) => [`${h} h`, X(h)]), yt, "hours with the AC off", "room");
    const says = [];
    series.forEach(({ z, at }) => {
      const pts = []; for (let h = 0; h <= 12; h += 0.25) pts.push([X(h), Y(at(h))]);
      tip(el(s, "path", { d: path(pts), fill: "none", stroke: z.color, "stroke-width": 2.5, "stroke-linecap": "round" }), z.name);
      [3, 6].forEach((h) => tip(el(s, "circle", { cx: X(h), cy: Y(at(h)), r: 4.5, fill: z.color, stroke: "var(--card-background-color)", "stroke-width": 2 }), `${z.name} after ${h} h: ${f1(at(h))} °C`));
      says.push(`${esc(z.name)} ${f1(at(3))} °C after 3 h, ${f1(at(6))} °C after 6 h`);
    });
    this._legend(card, series.map(({ z }) => [z.color, z.name]));
    this._says(card, `From ${start} °C with ${outdoor} °C outside: ${says.join("; ")}.`);
  }

  // 4 · AC strength -------------------------------------------------------------------------------------
  _cardAc(grid, zones, any, entry) {
    const card = this._card(grid, { kicker: "4 · AC strength", title: "What a running head does to each room", q: "Learned warming and cooling once a head has run for half an hour (its first half hour does more), with how sure the model is (±2 standard deviations)." });
    if (!any) { this._empty(card, "Needs some learned data first."); return; }
    const rows = zones.filter((z) => z.samples > 0).flatMap((z) => [
      { z, label: `${z.name} · heat`, v: z.steady.heat, sd: z.steady.heat_sd },
      { z, label: `${z.name} · cool`, v: z.steady.cool, sd: z.steady.cool_sd },
    ]);
    const lim = Math.max(3, Math.ceil(Math.max(...rows.map((r) => Math.abs(r.v) + 2 * r.sd))));
    const W = 520, rowH = 34, H = rows.length * rowH + 44, x0 = 150, x1 = 465;
    const s = this._svg(card, W, H);
    const X = (v) => x0 + ((v + lim) / (2 * lim)) * (x1 - x0);
    for (let v = -lim; v <= lim; v += 1) {
      el(s, "line", { x1: X(v), x2: X(v), y1: 6, y2: H - 30, stroke: "var(--divider-color)", "stroke-opacity": v === 0 ? 1 : 0.4 });
      el(s, "text", { x: X(v), y: H - 16, "text-anchor": "middle" }, v > 0 ? `+${v}` : v < 0 ? `−${-v}` : "0");
    }
    el(s, "text", { x: (x0 + x1) / 2, y: H - 2, "text-anchor": "middle" }, "°C per hour");
    rows.forEach((r, i) => {
      const y = 10 + i * rowH, a = X(0), bx = X(r.v);
      el(s, "text", { x: x0 - 8, y: y + 12, "text-anchor": "end", class: "lbl" }, r.label);
      const g = el(s, "g");
      el(g, "rect", { x: Math.min(a, bx), y, width: Math.max(1, Math.abs(bx - a)), height: 16, rx: 4, fill: r.z.color, "fill-opacity": r.z.confident ? 1 : 0.5 });
      el(g, "line", { x1: X(r.v - 2 * r.sd), x2: X(r.v + 2 * r.sd), y1: y + 8, y2: y + 8, stroke: "var(--primary-text-color)", "stroke-width": 1.5 });
      tip(g, `${r.label}: ${sign(r.v, 2)} °C/h (±${(2 * r.sd).toFixed(2)})`);
      el(s, "text", { x: W - 4, y: y + 12, "text-anchor": "end", class: "lbl" }, sign(r.v));
    });
    const says = zones.filter((z) => z.samples > 0).map((z) => `${esc(z.name)} draws about ${f1(z.typical_kw)} kW running on its own and, once running, moves it <b>${sign(z.steady.heat)} °C/h heating</b> or <b>${sign(z.steady.cool)} °C/h cooling</b>${this._learningTag(z)}`);
    const from = { measured: "measured while every head is off", option: "set in the options", default: "a default until it is measured with every head off" }[entry.standby_from];
    if (entry.standby_w != null && from) says.push(`With every head off the AC draws ${f1(entry.standby_w)} W (${from})`);
    this._says(card, says.join(". ") + ".");
  }

  // 5 · Head vs room -------------------------------------------------------------------------------------
  _cardHead(grid, zones) {
    const card = this._card(grid, { kicker: "5 · Head vs room", title: "How far each head's own reading is from the room", q: "Room temperature minus the head's reading, by what the AC was doing. Big dot = learned offset; small dots = readings, one every 30 min." });
    const states = [["idle", "Idle"], ["cool", "Cooling"], ["heat", "Heating"]];
    const have = zones.some((z) => Object.values(z.head_samples || {}).some((v) => v.length) || Object.values(z.head_count || {}).some((c) => c > 0));
    if (!have) { this._empty(card, "Collecting readings: one every 30 minutes while the head reports a temperature."); return; }
    const all = zones.flatMap((z) => [...Object.values(z.head_samples || {}).flat(), ...Object.entries(z.head_offset || {}).filter(([k]) => (z.head_count || {})[k]).map(([, v]) => v)]);
    const lo = Math.max(-8, Math.floor(Math.min(-2, ...all))), hi = Math.min(4, Math.ceil(Math.max(1, ...all)));
    const W = 520, bandH = 26 * zones.length + 14, H = states.length * bandH + 46, x0 = 80, x1 = 505;
    const s = this._svg(card, W, H);
    const X = (v) => x0 + ((clamp(v, lo, hi) - lo) / (hi - lo)) * (x1 - x0);
    for (let v = lo; v <= hi; v += 1) {
      el(s, "line", { x1: X(v), x2: X(v), y1: 4, y2: H - 34, stroke: "var(--divider-color)", "stroke-opacity": v === 0 ? 1 : 0.4 });
      el(s, "text", { x: X(v), y: H - 20, "text-anchor": "middle" }, (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v) + "°");
    }
    el(s, "text", { x: (x0 + x1) / 2, y: H - 4, "text-anchor": "middle" }, `room minus head reading (clipped to ${lo}…+${hi})`);
    states.forEach(([key, label], si) => {
      const top = 8 + si * bandH;
      el(s, "text", { x: x0 - 10, y: top + bandH / 2, "text-anchor": "end", class: "lbl" }, label);
      zones.forEach((z, zi) => {
        const y = top + 8 + zi * 26;
        const samples = (z.head_samples || {})[key] || [];
        samples.forEach((v, k) => tip(el(s, "circle", { cx: X(v), cy: y + ((k % 5) - 2) * 2, r: 2.4, fill: z.color, "fill-opacity": 0.35 }), `${z.name}, ${label.toLowerCase()}: room ${sign(v)} °C vs head`));
        const off = (z.head_offset || {})[key];
        if (off !== undefined && (z.head_count || {})[key]) {
          tip(el(s, "circle", { cx: X(off), cy: y, r: 6, fill: z.color, stroke: "var(--card-background-color)", "stroke-width": 2 }),
            `${z.name}, ${label.toLowerCase()}: learned offset ${sign(off)} °C from ${(z.head_count || {})[key]} readings`);
        }
      });
    });
    this._legend(card, zones.map((z) => [z.color, z.name]));
    const says = [];
    zones.forEach((z) => {
      const h = (z.head_offset || {}).heat;
      if (h !== undefined && (z.head_count || {}).heat) says.push(`while heating, the ${esc(z.name.toLowerCase())} head reads <b>${f1(Math.abs(h))} °C ${h < 0 ? "warmer" : "cooler"}</b> than the room`);
      for (const fam of ["cool", "heat"]) {
        const n = (z.setpoint_count || {})[fam] || 0, bias = (z.setpoint_bias || {})[fam];
        if (n > 0 && bias !== undefined) says.push(`${fam === "cool" ? "cooling" : "heating"}, the ${esc(z.name.toLowerCase())} settles <b>${f1(Math.abs(bias))} °C ${bias < 0 ? "below" : "above"}</b> its setpoint (${n} checks)`);
      }
    });
    this._says(card, says.length ? says.join("; ") + ". The spread shows how much an individual head reading can be off." : "No settled heating or cooling periods yet, so no setpoint correction has been learned.");
  }

  // 6 · Trust ------------------------------------------------------------------------------------------------
  _cardTrust(grid, zones) {
    const card = this._card(grid, { kicker: "6 · Trust", title: "How well the model explains what actually happened", q: "Each dot is a 30-minute sample it learned from: what it predicted vs what the room actually did.", wide: true });
    const withFit = zones.filter((z) => (z.fit || []).length);
    if (!withFit.length) { this._empty(card, "No samples yet. The first appears after 30 minutes of data."); return; }
    this._legend(card, [[MODE.off, "AC off"], [MODE.heat, "heating"], [MODE.cool, "cooling"]]);
    const multi = document.createElement("div");
    multi.className = "multi";
    card.appendChild(multi);
    const says = [];
    withFit.forEach((z, i) => {
      const pw = 360, ph = 330;
      const s = el(multi, "svg", { viewBox: `0 0 ${pw} ${ph}`, role: "img", style: `max-width:${pw}px` });
      const abs = z.fit.flatMap((r) => [Math.abs(r[0]), Math.abs(r[1])]).sort((p, q) => p - q);
      const lim = Math.max(1, Math.ceil(abs[Math.floor(abs.length * 0.98)] * 2) / 2);
      const b = { x0: 48, y0: 44, x1: pw - 14, y1: ph - 46 };
      const X = (v) => b.x0 + ((clamp(v, -lim, lim) + lim) / (2 * lim)) * (b.x1 - b.x0), Y = (v) => b.y1 - ((clamp(v, -lim, lim) + lim) / (2 * lim)) * (b.y1 - b.y0);
      const ticks = (lim >= 2 ? [-lim, -1, 0, 1, lim] : [-lim, 0, lim]).map((v) => [v > 0 ? `+${v}` : v < 0 ? `−${-v}` : "0", v]);
      axes(s, b, ticks.map(([t, v]) => [t, X(v)]), ticks.map(([t, v]) => [t, Y(v)]), "predicted °C/h", "actual °C/h");
      el(s, "line", { x1: X(-lim), y1: Y(-lim), x2: X(lim), y2: Y(lim), stroke: "var(--secondary-text-color)", "stroke-dasharray": "3 4" });
      z.fit.forEach(([p, a, m]) => tip(el(s, "circle", { cx: X(p), cy: Y(a), r: 2.8, fill: MODE[m] || MODE.off, "fill-opacity": 0.6 }), `${z.name}: predicted ${sign(p, 2)}, actual ${sign(a, 2)} °C/h (${m})`));
      el(s, "text", { x: (b.x0 + b.x1) / 2, y: 14, "text-anchor": "middle", class: "lbl" }, z.name);
      const n = z.fit.length, mp = z.fit.reduce((t, r) => t + r[0], 0) / n, ma = z.fit.reduce((t, r) => t + r[1], 0) / n;
      const vp = z.fit.reduce((t, r) => t + (r[0] - mp) ** 2, 0), va = z.fit.reduce((t, r) => t + (r[1] - ma) ** 2, 0);
      const cov = z.fit.reduce((t, r) => t + (r[0] - mp) * (r[1] - ma), 0);
      const r2 = vp > 0 && va > 0 ? (cov * cov) / (vp * va) : 0;
      const clipped = z.fit.filter((r) => Math.abs(r[0]) > lim || Math.abs(r[1]) > lim).length;
      if (clipped) el(s, "text", { x: b.x1, y: b.y0 - 6, "text-anchor": "end" }, `${clipped} beyond ±${lim} drawn on the edge`);
      const vs = (k, label) => { const v = (z.skill || {})[k]; return v ? `${label} ${v[0].toFixed(2)} vs ${v[1].toFixed(2)} for no change` : null; };
      const skill = [vs("off", "AC off"), vs("running", "running")].filter(Boolean).join(", ");
      says.push(n >= 20
        ? `${esc(z.name)}: typical error <b>${z.rmse.toFixed(2)} °C/h</b>, explains <b>${Math.round(r2 * 100)}%</b> of the ups and downs (${n} samples)${skill ? `; ${skill} °C/h` : ""}`
        : `${esc(z.name)}: only ${n} sample${n === 1 ? "" : "s"} so far`);
    });
    this._says(card, says.join("; ") + ". Dots on the dashed line are perfect predictions. The rest is what the model can't see: doors, windows, cooking, showers, people, and clouds its sun estimate misses.");
  }
}

if (!customElements.get("ac-optimiser-report")) customElements.define("ac-optimiser-report", AcOptimiserReport);
