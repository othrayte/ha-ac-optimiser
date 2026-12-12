// AC Optimiser: comfort schedule card and its editor dialog.
//
// The card shows what a comfort schedule (a `schedule` helper whose blocks carry `min`/`max` data) has
// just done and will do soon. Tapping it opens the editor dialog, which edits the whole week and saves
// back to the helper. No build step and no dependencies; styling follows the active HA theme.
//
//   type: custom:ac-optimiser-schedule-card
//   entity: schedule.living_room_comfort
//   name: Living Room        # default: the helper's name
//   icon: mdi:calendar-clock
//   hours_back: 2            # graph window around now
//   hours_ahead: 4
//   show_graph: true         # false: just the values
//   show_fade: false         # the soft fade outside the band, here and in the editor
//
// Times are the schedule's own (the HA server's time zone), shown in the user's 12/24 h format.

const CARD_TAG = "ac-optimiser-schedule-card";
const DIALOG_TAG = "ac-optimiser-schedule-dialog";
const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const FALLBACK_BAND = { default_low: 18, default_high: 26, zones: [] };

const MDI = {
  calendarClock: "M15,13H16.5V15.82L18.94,17.23L18.19,18.53L15,16.69V13M19,8H5V19H9.67C9.24,18.09 9,17.07 9,16A7,7 0 0,1 16,9C17.07,9 18.09,9.24 19,9.67V8M5,21C3.89,21 3,20.1 3,19V5C3,3.89 3.89,3 5,3H6V1H8V3H16V1H18V3H19A2,2 0 0,1 21,5V11.1C22.24,12.36 23,14.09 23,16A7,7 0 0,1 16,23C14.09,23 12.36,22.24 11.1,21H5M16,11.15A4.85,4.85 0 0,0 11.15,16C11.15,18.68 13.32,20.85 16,20.85A4.85,4.85 0 0,0 20.85,16C20.85,13.32 18.68,11.15 16,11.15Z",
  close: "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z",
  undo: "M12.5,8C9.85,8 7.45,9 5.6,10.6L2,7V16H11L7.38,12.38C8.77,11.22 10.54,10.5 12.5,10.5C16.04,10.5 19.05,12.81 20.1,16L22.47,15.22C21.08,11.03 17.15,8 12.5,8Z",
  redo: "M18.4,10.6C16.55,9 14.15,8 11.5,8C6.85,8 2.92,11.03 1.54,15.22L3.9,16C4.95,12.81 7.95,10.5 11.5,10.5C13.45,10.5 15.23,11.22 16.62,12.38L13,16H22V7L18.4,10.6Z",
  delete: "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z",
  copy: "M19,21H8V7H19M19,5H8A2,2 0 0,0 6,7V21A2,2 0 0,0 8,23H19A2,2 0 0,0 21,21V7A2,2 0 0,0 19,5M16,1H4A2,2 0 0,0 2,3V17H4V3H16V1Z",
  split: "M11.43,3.23L12,4L12.57,3.23V3.24C13.12,2.5 14,2 15,2A3,3 0 0,1 18,5C18,5.35 17.94,5.69 17.83,6H20A2,2 0 0,1 22,8V20A2,2 0 0,1 20,22H4A2,2 0 0,1 2,20V8A2,2 0 0,1 4,6H6.17C6.06,5.69 6,5.35 6,5A3,3 0 0,1 9,2C10,2 10.88,2.5 11.43,3.24V3.23M4,8V20H11A1,1 0 0,1 12,19A1,1 0 0,1 13,20H20V8H15L14.9,8L17,10.92L15.4,12.1L12.42,8H11.58L8.6,12.1L7,10.92L9.1,8H9L4,8M9,4A1,1 0 0,0 8,5A1,1 0 0,0 9,6A1,1 0 0,0 10,5A1,1 0 0,0 9,4M15,4A1,1 0 0,0 14,5A1,1 0 0,0 15,6A1,1 0 0,0 16,5A1,1 0 0,0 15,4M12,16A1,1 0 0,1 13,17A1,1 0 0,1 12,18A1,1 0 0,1 11,17A1,1 0 0,1 12,16M12,13A1,1 0 0,1 13,14A1,1 0 0,1 12,15A1,1 0 0,1 11,14A1,1 0 0,1 12,13M12,10A1,1 0 0,1 13,11A1,1 0 0,1 12,12A1,1 0 0,1 11,11A1,1 0 0,1 12,10Z", // mdi:paper-cut-vertical
  restore: "M13,3A9,9 0 0,0 4,12H1L4.89,15.89L4.96,16.03L9,12H6A7,7 0 0,1 13,5A7,7 0 0,1 20,12A7,7 0 0,1 13,19C11.07,19 9.32,18.21 8.06,16.94L6.64,18.36C8.27,20 10.5,21 13,21A9,9 0 0,0 22,12A9,9 0 0,0 13,3Z",
  snowflake: "M20.79,13.95L18.46,14.57L16.46,13.44V10.56L18.46,9.43L20.79,10.05L21.31,8.12L19.54,7.65L20,5.88L18.07,5.36L17.45,7.69L15.45,8.82L13,7.38V5.12L14.71,3.41L13.29,2L12,3.29L10.71,2L9.29,3.41L11,5.12V7.38L8.5,8.82L6.5,7.69L5.92,5.36L4,5.88L4.47,7.65L2.7,8.12L3.22,10.05L5.55,9.43L7.55,10.56V13.45L5.55,14.58L3.22,13.96L2.7,15.89L4.47,16.36L4,18.12L5.93,18.64L6.55,16.31L8.55,15.18L11,16.62V18.88L9.29,20.59L10.71,22L12,20.71L13.29,22L14.7,20.59L13,18.88V16.62L15.5,15.17L17.5,16.3L18.12,18.63L20,18.12L19.53,16.35L21.3,15.88L20.79,13.95M9.5,10.56L12,9.11L14.5,10.56V13.44L12,14.89L9.5,13.44V10.56Z",
  fire: "M17.66 11.2C17.43 10.9 17.15 10.64 16.89 10.38C16.22 9.78 15.46 9.35 14.82 8.72C13.33 7.26 13 4.85 13.95 3C13 3.23 12.17 3.75 11.46 4.32C8.87 6.4 7.85 10.07 9.07 13.22C9.11 13.32 9.15 13.42 9.15 13.55C9.15 13.77 9 13.97 8.8 14.05C8.57 14.15 8.33 14.09 8.14 13.93C8.08 13.88 8.04 13.83 8 13.76C6.87 12.33 6.69 10.28 7.45 8.64C5.78 10 4.87 12.3 5 14.47C5.06 14.97 5.12 15.47 5.29 15.97C5.43 16.57 5.7 17.17 6 17.7C7.08 19.43 8.95 20.67 10.96 20.92C13.1 21.19 15.39 20.8 17.03 19.32C18.86 17.66 19.5 15 18.56 12.72L18.43 12.46C18.22 12 17.66 11.2 17.66 11.2M14.5 17.5C14.22 17.74 13.76 18 13.4 18.1C12.28 18.5 11.16 17.94 10.5 17.28C11.69 17 12.4 16.12 12.61 15.23C12.78 14.43 12.46 13.77 12.33 13C12.21 12.26 12.23 11.63 12.5 10.94C12.69 11.32 12.89 11.7 13.13 12C13.9 13 15.11 13.44 15.37 14.8C15.41 14.94 15.43 15.08 15.43 15.23C15.46 16.05 15.1 16.95 14.5 17.5H14.5Z",
};

// ------------------------------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const clone = (x) => JSON.parse(JSON.stringify(x));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const num = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
const deg = (v) => `${num(v)}°`;
const ends = (blocks, i) => (i + 1 < blocks.length ? blocks[i + 1].start : 1440);
const svgIcon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="${d}"/></svg>`;

// "07:10:00" -> 430. Ends round up to the minute, so "23:59:59" (common in YAML) and "23:59:59.999999" (how
// get_schedule writes the end of the day) both reach 1440 rather than leaving a one-minute gap.
function toMin(s, roundUp = false) {
  const [h, m, sec] = String(s || "0:0").split(":");
  return Math.min(1440, Number(h) * 60 + Number(m) + (roundUp && parseFloat(sec || "0") > 0 ? 1 : 0));
}
const hhmmss = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}:00`;

// Widen [lo, hi] to at least `span`, centred on `target` where the data allows: the data always stays in view.
function fitSpan(lo, hi, span, target) {
  if (hi - lo >= span) return [lo, hi];
  const mid = target == null || !isFinite(target) ? (lo + hi) / 2 : target;
  const start = Math.min(lo, Math.max(hi - span, mid - span / 2));
  return [start, start + span];
}

// Temperature scale: the schedule is in the user's unit, so limits and steps follow it.
function scale(hass) {
  const unit = hass?.config?.unit_system?.temperature || "°C";
  const f = unit === "°F";
  return { unit, tMin: f ? 50 : 10, tMax: f ? 95 : 35, step: f ? 1 : 0.5, pad: f ? 5 : 3, span: f ? 20 : 12, cardSpan: f ? 14 : 8 };
}

// The schedule runs on the HA server's clock: "now" as (weekday 0 = Monday, minutes since midnight) there.
function serverNow(hass) {
  const tz = hass?.config?.time_zone;
  let parts;
  try {
    parts = new Intl.DateTimeFormat("en-US", { timeZone: tz, weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
  } catch (e) {
    parts = new Intl.DateTimeFormat("en-US", { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date());
  }
  const get = (t) => parts.find((p) => p.type === t)?.value;
  const wd = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(get("weekday"));
  return { wd: Math.max(0, wd), min: (Number(get("hour")) % 24) * 60 + Number(get("minute")) };
}

// Wall-clock formatting in the user's language and 12/24 h choice.
function formats(hass) {
  const loc = hass?.locale || {};
  const lang = loc.time_format === "system" ? undefined : loc.language || hass?.language;
  let h12;
  if (loc.time_format === "12") h12 = true;
  else if (loc.time_format === "24") h12 = false;
  else h12 = ["h11", "h12"].includes(new Intl.DateTimeFormat(lang, { hour: "numeric" }).resolvedOptions().hourCycle);
  const tf = new Intl.DateTimeFormat(lang, { hour: h12 ? "numeric" : "2-digit", minute: "2-digit", hourCycle: h12 ? "h12" : "h23" });
  const wdS = new Intl.DateTimeFormat(loc.language || undefined, { weekday: "short" });
  const wdL = new Intl.DateTimeFormat(loc.language || undefined, { weekday: "long" });
  const monday = (i) => new Date(2024, 0, 1 + i); // 1 Jan 2024 was a Monday
  return {
    time: (m) => (m >= 1440 && !h12 ? "24:00" : tf.format(new Date(2000, 0, 1, Math.floor(m / 60) % 24, m % 60))),
    dayShort: (i) => wdS.format(monday(i)),
    dayLong: (i) => wdL.format(monday(i)),
  };
}

// One day of `get_schedule` / `schedule/list` blocks -> contiguous editor blocks {start, min, max, data, fill}.
// Times the schedule doesn't cover use the optimiser's default band; they become blocks too (fill: true,
// data: null), so the whole day can be drawn and edited, and are written back as gaps unless changed.
// Blocks without min/max likewise show the default band and keep their data as it was unless changed.
function dayBlocks(list, info) {
  const dlo = info.default_low, dhi = info.default_high;
  const src = (list || [])
    .map((b) => ({ s: toMin(b.from), e: toMin(b.to, true) || 1440, data: b.data ?? null }))
    .filter((b) => b.e > b.s)
    .sort((a, b) => a.s - b.s);
  const out = [];
  let t = 0;
  for (const b of src) {
    if (b.e <= t) continue;
    if (b.s > t) out.push({ start: t, min: dlo, max: dhi, data: null, fill: true });
    const d = b.data || {};
    const ok = d.min != null && d.max != null && Number.isFinite(Number(d.min)) && Number.isFinite(Number(d.max));
    let lo = ok ? Number(d.min) : dlo, hi = ok ? Number(d.max) : dhi;
    if (hi < lo) [lo, hi] = [hi, lo];
    out.push({ start: Math.max(t, b.s), min: lo, max: hi, data: b.data, fill: !ok });
    t = b.e;
  }
  if (t < 1440) out.push({ start: t, min: dlo, max: dhi, data: null, fill: true });
  return out;
}
const weekBlocks = (sched, info) => DAYS.map((d) => dayBlocks(sched?.[d], info));

// Editor blocks -> the helper's format. Untouched default-band blocks go back exactly as they came.
function toHelper(blocks, info) {
  return blocks.flatMap((b, i) => {
    const keep = b.fill && b.min === info.default_low && b.max === info.default_high;
    if (keep && b.data == null) return [];
    return [{ from: hhmmss(b.start), to: hhmmss(ends(blocks, i)), data: keep ? b.data : { ...(b.data || {}), min: b.min, max: b.max } }];
  });
}

// A block still on the optimiser's default band (a time the schedule doesn't cover, or a block without
// min/max): drawn with dashed lines until its temperatures are changed, which makes it a real block.
const isDefault = (b, info) => !!b.fill && !!info && b.min === info.default_low && b.max === info.default_high;

// Step lines from a list of points [x, y, block or null]. A level run whose block is on the default band is
// dashed; everything else (the steps between blocks included) is solid.
function stepLines(pts, info, color, extraSolid = []) {
  const solid = [...extraSolid], dashed = [];
  for (let i = 0; i + 1 < pts.length; i++) {
    const [x1, y1, b1] = pts[i], [x2, y2, b2] = pts[i + 1];
    if (x1 === x2 && y1 === y2) continue;
    (b1 && b1 === b2 && isDefault(b1, info) ? dashed : solid).push(`M${x1},${y1} L${x2},${y2}`);
  }
  const attrs = `fill="none" stroke="${color}" stroke-width="2.5"`;
  return (solid.length ? `<path d="${solid.join(" ")}" ${attrs} stroke-linecap="round"/>` : "")
    + (dashed.length ? `<path d="${dashed.join(" ")}" ${attrs} stroke-dasharray="5 4"/>` : "");
}

// Band at absolute minute m (minutes from today's midnight; negative = earlier days) of a week of blocks.
function bandAt(week, wd0, m) {
  const day = week[(((wd0 + Math.floor(m / 1440)) % 7) + 7) % 7], mins = ((m % 1440) + 1440) % 1440;
  let cur = day[0];
  for (const b of day) if (b.start <= mins) cur = b;
  return cur;
}
// Every change of band between a and b (absolute minutes), as [minute, block]; the first is the band at a.
function changes(week, wd0, a, b) {
  const out = [[a, bandAt(week, wd0, a)]];
  for (let dayStart = Math.floor(a / 1440) * 1440; dayStart <= b; dayStart += 1440) {
    const day = week[(((wd0 + dayStart / 1440) % 7) + 7) % 7];
    for (const blk of day) {
      const m = dayStart + blk.start, prev = out[out.length - 1][1];
      if (m > a && m < b && (prev.min !== blk.min || prev.max !== blk.max || !!prev.fill !== !!blk.fill)) out.push([m, blk]);
    }
  }
  return out;
}

async function fetchSchedule(hass, entityId) {
  const res = await hass.callService("schedule", "get_schedule", {}, { entity_id: entityId }, false, true);
  return (res?.response || res || {})[entityId] || {};
}
async function fetchInfo(hass, entityId) {
  try {
    return { ...FALLBACK_BAND, ...(await hass.callWS({ type: "ac_optimiser/schedule_info", entity_id: entityId })) };
  } catch (e) {
    return { ...FALLBACK_BAND };
  }
}

// Gradients outside the band: strongest against the line, gone 15px out. Light and dark differ in strength.
const fadeDefs = (id) => ["h", "c"].map((k) => {
  const c = k === "h" ? "var(--state-climate-heat-color, #ff8100)" : "var(--state-climate-cool-color, #2b9af9)";
  const dir = k === "h" ? 'y1="0" y2="1"' : 'y1="1" y2="0"';
  return `<linearGradient id="${id}-g${k}" x1="0" x2="0" ${dir}><stop offset="0" stop-color="${c}" style="stop-opacity: var(--acs-fade-a0)"/><stop offset=".4" stop-color="${c}" style="stop-opacity: var(--acs-fade-a1)"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></linearGradient>`;
}).join("");
const FADE_H = 15;
const fadeVars = (dark) => `--acs-fade-a0: ${dark ? 0.4 : 0.3}; --acs-fade-a1: ${dark ? 0.22 : 0.17};`;

// ============================================================================================= card
const CARD_CSS = `
  :host { display: block; }
  ha-card { position: relative; overflow: hidden; cursor: pointer; height: 100%; display: flex; flex-direction: column; outline: none; }
  ha-card:focus-visible { box-shadow: 0 0 0 2px var(--primary-color); }
  ha-card::after { content: ""; position: absolute; inset: 0; pointer-events: none; background: rgba(var(--rgb-primary-text-color, 33, 33, 33), .04); opacity: 0; transition: opacity .15s; }
  @media (hover: hover) { ha-card:hover::after { opacity: 1; } }
  .header { display: flex; align-items: center; padding: 8px 16px 0; }
  .name { flex: 1; min-width: 0; font-size: 16px; font-weight: 500; line-height: 40px; color: var(--secondary-text-color);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .icon { width: 24px; height: 24px; color: var(--state-icon-color); flex: none; --mdc-icon-size: 24px; display: flex; }
  .icon svg { width: 24px; height: 24px; }
  .info { padding: 0 16px 16px; margin-top: -4px; }
  .body { position: relative; }
  .body .info { position: absolute; left: 0; top: 0; pointer-events: none; padding-bottom: 0;
    text-shadow: 0 0 3px var(--card-background-color), 0 0 3px var(--card-background-color), 0 0 6px var(--card-background-color); }
  .body svg { display: block; width: 100%; overflow: visible; }
  svg text.bg { fill: var(--disabled-text-color); font: 500 12px var(--ha-font-family-body, Roboto, Noto, sans-serif); }
  .value { font-size: 28px; line-height: 33.6px; margin-right: 4px; color: var(--primary-text-color); }
  .unit { font-size: 16px; color: var(--secondary-text-color); }
  .next { color: var(--secondary-text-color); line-height: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .warn { padding: 16px; color: var(--error-color, #db4437); }
`;

class ScheduleCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._week = null;
    this._info = null;
    this._seq = 0;
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass?.states || {}).find((e) => e.startsWith("schedule."));
    return { entity: entity || "", hours_back: 2, hours_ahead: 4, show_graph: true, show_fade: false };
  }

  static getConfigForm() {
    const LABELS = {
      entity: "Schedule", name: "Name", icon: "Icon", hours_back: "Hours to show before now", hours_ahead: "Hours to show after now",
      show_graph: "Show graph", show_fade: "Fade outside the band",
    };
    return {
      schema: [
        { name: "entity", required: true, selector: { entity: { domain: "schedule" } } },
        { type: "grid", name: "", schema: [
          { name: "name", selector: { text: {} } },
          { name: "icon", selector: { icon: {} }, context: { icon_entity: "entity" } },
        ] },
        { type: "grid", name: "", schema: [
          { name: "hours_back", default: 2, selector: { number: { min: 0, max: 24, step: 1, mode: "box", unit_of_measurement: "h" } } },
          { name: "hours_ahead", default: 4, selector: { number: { min: 1, max: 48, step: 1, mode: "box", unit_of_measurement: "h" } } },
        ] },
        { name: "show_graph", default: true, selector: { boolean: {} } },
        { name: "show_fade", default: false, selector: { boolean: {} } },
      ],
      computeLabel: (s) => LABELS[s.name],
      computeHelper: (s) => (s.name === "show_fade" ? "Also applies in the editor this card opens" : undefined),
    };
  }

  setConfig(config) {
    if (!config || typeof config.entity !== "string" || !config.entity.startsWith("schedule.")) {
      throw new Error("Choose a schedule helper (entity: schedule.…)");
    }
    const changed = !this._config || this._config.entity !== config.entity;
    this._config = { hours_back: 2, hours_ahead: 4, show_graph: true, show_fade: false, ...config };
    if (changed) {
      this._week = null;
      this._info = null;
      this._raw = null;
      if (this._hass) this._load();
    }
    this._render();
  }

  set hass(hass) {
    const old = this._hass;
    this._hass = hass;
    if (this._dialog) this._dialog.hass = hass;
    if (!this._config) return;
    const st = hass.states[this._config.entity];
    const dark = !!hass.themes?.darkMode;
    const stateChanged = st !== this._stateObj;
    if (!old || stateChanged || dark !== this._dark || old.locale !== hass.locale) {
      this._stateObj = st;
      this._dark = dark;
      if (stateChanged || !this._week) this._load();
      this._render();
    }
  }

  getCardSize() {
    return this._config?.show_graph === false ? 2 : 4;
  }

  getGridOptions() {
    return { columns: 6, min_columns: 4 };
  }

  connectedCallback() {
    // The schedule moves on with the clock, not only when hass changes. Re-read it now and then too: an edit
    // elsewhere (HA's helper settings) that doesn't touch the current block changes no state.
    const tick = () => {
      if (Date.now() - (this._loadedAt || 0) > 5 * 60000) this._load();
      this._render();
      this._timer = setTimeout(tick, 60000 - (Date.now() % 60000) + 50);
    };
    this._timer = setTimeout(tick, 60000 - (Date.now() % 60000) + 50);
    this._ro = new ResizeObserver(() => {
      const w = this.clientWidth;
      if (w && w !== this._w) this._render();
    });
    this._ro.observe(this);
  }

  disconnectedCallback() {
    clearTimeout(this._timer);
    this._ro?.disconnect();
  }

  async _load() {
    const hass = this._hass, id = this._config?.entity;
    if (!hass || !id || !hass.states[id]) return;
    const seq = ++this._seq;
    try {
      const [raw, info] = await Promise.all([fetchSchedule(hass, id), this._info || fetchInfo(hass, id)]);
      if (seq !== this._seq) return;
      this._raw = raw;
      this._info = info;
      this._week = weekBlocks(raw, info);
      this._loadedAt = Date.now();
      this._error = null;
    } catch (e) {
      if (seq !== this._seq) return;
      this._error = e?.message || String(e);
    }
    this._render();
  }

  _openEditor() {
    if (!this._hass || !this._config) return;
    const st = this._hass.states[this._config.entity];
    const dlg = document.createElement(DIALOG_TAG);
    this._dialog = dlg;
    document.body.appendChild(dlg);
    dlg.open({
      hass: this._hass,
      entityId: this._config.entity,
      title: this._config.name || st?.attributes?.friendly_name || this._config.entity,
      showFade: this._config.show_fade === true,
      raw: this._raw,
      info: this._info,
      onClosed: (saved) => {
        this._dialog = null;
        dlg.remove();
        if (saved) this._load();
      },
    });
  }

  _render() {
    const hass = this._hass, cfg = this._config;
    if (!hass || !cfg) return;
    const W = this.clientWidth;
    this._w = W;
    const root = this.shadowRoot;
    if (!root.querySelector("ha-card")) {
      root.innerHTML = `<style>${CARD_CSS}</style><ha-card tabindex="0" role="button"></ha-card>`;
      const card = root.querySelector("ha-card");
      card.addEventListener("click", () => this._openEditor());
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          this._openEditor();
        }
      });
    }
    const card = root.querySelector("ha-card");
    card.style.cssText = fadeVars(!!hass.themes?.darkMode);
    const st = hass.states[cfg.entity];
    const name = cfg.name || st?.attributes?.friendly_name || cfg.entity;
    card.setAttribute("aria-label", `${name}: comfort schedule`);
    const icon = cfg.icon ? `<ha-icon class="icon" icon="${esc(cfg.icon)}"></ha-icon>` : `<span class="icon">${svgIcon(MDI.calendarClock)}</span>`;
    const header = `<div class="header"><div class="name">${esc(name)}</div>${icon}</div>`;
    if (!st) {
      card.innerHTML = `${header}<div class="warn">Entity not available: ${esc(cfg.entity)}</div>`;
      return;
    }
    const sc = scale(hass), f = formats(hass), now = serverNow(hass), week = this._week;
    if (!week) {
      card.innerHTML = `${header}<div class="info"><span class="value">–</span><span class="unit">${esc(sc.unit)}</span>
        <div class="next">${this._error ? esc(this._error) : "Loading…"}</div></div>`;
      return;
    }
    const nowMin = now.min, cur = bandAt(week, now.wd, nowMin);
    const next = changes(week, now.wd, nowMin, nowMin + 7 * 1440).find(([, s]) => s.min !== cur.min || s.max !== cur.max);
    let nextText = "";
    if (next) {
      const dayOff = Math.floor(next[0] / 1440);
      const when = f.time(((next[0] % 1440) + 1440) % 1440);
      nextText = `${num(next[1].min)} – ${num(next[1].max)}° from ${when}${dayOff ? " " + f.dayShort((now.wd + dayOff) % 7) : ""}`;
    }
    const info = `<div class="info"><span class="value">${num(cur.min)} – ${num(cur.max)}</span><span class="unit">${esc(sc.unit)}</span>
      ${nextText ? `<div class="next">${esc(nextText)}</div>` : ""}</div>`;
    const graph = cfg.show_graph !== false && W > 0;
    card.innerHTML = header + (graph ? `<div class="body">${info}</div>` : info);
    if (!graph) return;

    // Graph: the editor's styling (2.5px step lines, fades outside the band, the faint "now" marker), zoomed on
    // the window around now, under the value. The value and next change sit over its top-left: lines may rise
    // beside them but pass below them.
    const body = card.querySelector(".body");
    const back = Math.max(0, Number(cfg.hours_back) || 0), ahead = Math.max(0.5, Number(cfg.hours_ahead) || 4);
    const a = nowMin - back * 60, b = nowMin + ahead * 60, segs = changes(week, now.wd, a, b);
    const end = (i) => (i + 1 < segs.length ? segs[i + 1][0] : b);
    const X = (m) => ((m - a) / (b - a)) * W;
    const vals = segs.flatMap(([, s]) => [s.min, s.max]);
    // At least cardSpan tall, with the band now in the middle where the schedule allows.
    const [lo, hi] = fitSpan(Math.min(...vals), Math.max(...vals), sc.cardSpan, (cur.min + cur.max) / 2);
    const bb = body.getBoundingClientRect();
    const rows = [...body.querySelectorAll(".info > .value, .info > .next")].map((r) => {
      const rb = r.getBoundingClientRect();
      const right = r.classList.contains("value") ? body.querySelector(".info > .unit").getBoundingClientRect().right : rb.left + Math.min(r.scrollWidth, rb.width);
      return { right: right - bb.left + 8, bottom: rb.bottom - bb.top + 6 };
    });
    const highUnder = (x) => Math.max(...segs.filter(([m]) => X(m) < x).map(([, s]) => s.max));
    // Height from the width like HA's graph footer, never less than the text plus 30px of lines: fixed per card
    // (not per moment) so the dashboard doesn't shift as the schedule moves on.
    const Hh = Math.max(Math.round(W * 0.3), Math.max(...rows.map((r) => r.bottom)) + 30 + 22), bot = Hh - 22;
    let k = (bot - 8) / (hi - lo);
    for (const r of rows) {
      const v = highUnder(r.right);
      if (v > lo) k = Math.min(k, (bot - r.bottom) / (v - lo));
    }
    const top = bot - k * (hi - lo);
    const Y = (v) => bot - ((v - lo) / (hi - lo)) * (bot - top);
    const step = (key, color) => stepLines(segs.flatMap(([m, s], i) => [[X(m), Y(s[key]), s], [X(end(i)), Y(s[key]), s]]), this._info, color);
    const uid = "c" + (this._uid ||= Math.random().toString(36).slice(2, 8));
    let g = `<defs>${fadeDefs(uid)}</defs>`;
    if (cfg.show_fade === true) segs.forEach(([m, s], i) => {
      if (isDefault(s, this._info)) return; // default-band times: dashed lines only
      const x0 = X(m), w = X(end(i)) - x0;
      g += `<rect x="${x0}" y="${Y(s.min)}" width="${w}" height="${FADE_H}" fill="url(#${uid}-gh)"/><rect x="${x0}" y="${Y(s.max) - FADE_H}" width="${w}" height="${FADE_H}" fill="url(#${uid}-gc)"/>`;
    });
    g += step("max", "var(--state-climate-cool-color, #2b9af9)") + step("min", "var(--state-climate-heat-color, #ff8100)");
    // "now" along the bottom edge; the triangle runs 1px past it so a fractional card position leaves no gap
    const nx = X(nowMin), right = nx + 8 + 26 <= W - 6;
    g += `<path d="M${nx - 5.8},${Hh + 1} L${nx + 5.8},${Hh + 1} L${nx},${Hh - 6} z" fill="var(--disabled-text-color)"/>`;
    g += `<text class="bg" x="${right ? nx + 8 : nx - 8}" y="${Hh - 3}" text-anchor="${right ? "start" : "end"}">now</text>`;
    body.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 ${W} ${Hh}" height="${Hh}" aria-hidden="true">${g}</svg>`);
  }
}

// =========================================================================================== editor
const SNAP = 5, MIN_BLOCK = 15;
const MODE_LABEL = { all: "Daily", split: "Weekends", each: "7 day" };
const PAD = 4, TOP = 4, BOT = 104, H = 124;
const EY = (TOP + BOT) / 2, KNOB_R = 13, KNOB_R_STACKED = 11, KNOB_W = 19, PILL_W = 66, PILL_H = 20, PILL_GAP = 2;

const DIALOG_CSS = `
  :host { position: fixed; z-index: 8; }
  * { box-sizing: border-box; }
  dialog { --heat: var(--state-climate-heat-color, #ff8100); --cool: var(--state-climate-cool-color, #2b9af9); --accent: var(--primary-color);
    --surface: var(--ha-dialog-surface-background, var(--card-background-color, #fff)); --line: var(--divider-color);
    --ring: var(--surface); --plot: var(--surface);
    border: 0; padding: 0; margin: 40px auto auto; width: min(760px, calc(100vw - 32px)); max-width: none; max-height: calc(100% - 80px);
    border-radius: 24px; background: var(--surface); color: var(--primary-text-color); display: flex; flex-direction: column; overflow: hidden;
    font: 14px/1.45 var(--ha-font-family-body, Roboto, Noto, sans-serif);
    box-shadow: rgba(0,0,0,.12) 0 6px 12px -3px, rgba(0,0,0,.2) 0 16px 32px -6px; }
  dialog:not([open]) { display: none; }
  dialog::backdrop { background: rgba(0, 0, 0, .32); }
  @media (max-width: 600px) {
    dialog { width: 100vw; margin: auto 0 0; max-height: calc(100% - 48px); border-radius: 24px 24px 0 0; }
  }
  /* header like ha-dialog-header: 48px close button, 20px/500 title; the day-pattern toggle on the right */
  .top { display: flex; flex-wrap: wrap; align-items: center; gap: 0 8px; padding: 10px 16px 4px 8px; flex: none; }
  .title { font-size: 20px; font-weight: 500; line-height: 24px; flex: 1 1 auto; min-width: 90px; margin: 0 4px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .top .seg { margin: 4px 0 4px auto; }
  .scroll { overflow-y: auto; padding: 0 24px; flex: 1 1 auto; min-height: 0; overscroll-behavior: contain; }
  .foot { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 24px 24px; flex: none; }
  @media (max-width: 600px) { .scroll { padding: 0 12px; } .foot { padding: 12px 16px 16px; } .top { padding-right: 12px; } }
  /* ha-icon-button: 48px target, 40px circular hover, icon at 60% of the text colour */
  .ib { position: relative; width: 48px; height: 48px; flex: none; border: 0; background: transparent; cursor: pointer; display: grid; place-items: center;
    color: color-mix(in srgb, var(--primary-text-color) 60%, transparent); border-radius: 9999px; padding: 0; }
  .top .ib { color: var(--primary-text-color); }
  .ib::before { content: ""; position: absolute; inset: 4px; border-radius: 9999px; background: currentColor; opacity: 0; transition: opacity .15s; }
  .ib:hover:not(:disabled)::before { opacity: .12; }
  .ib:active:not(:disabled)::before { opacity: .2; }
  .ib:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -4px; }
  .ib:disabled { color: var(--disabled-text-color); cursor: default; }
  .ib svg { width: 24px; height: 24px; position: relative; }
  /* ha-button: accent (Save) and plain (Cancel), 40px pills */
  .btn { height: 40px; padding: 0 16px; border: 0; border-radius: 9999px; cursor: pointer; font: 500 14px/14px var(--ha-font-family-body, Roboto, Noto, sans-serif); }
  .btn.accent { background: var(--ha-color-fill-primary-loud-resting, var(--primary-color)); color: var(--ha-color-on-primary-loud, #fff); }
  .btn.accent:hover:not(:disabled) { background: color-mix(in srgb, #000 10%, var(--ha-color-fill-primary-loud-resting, var(--primary-color))); }
  .btn.accent:disabled { background: var(--ha-color-fill-neutral-normal-resting, var(--secondary-background-color)); color: var(--disabled-text-color); cursor: default; }
  .btn.plain { background: transparent; color: var(--ha-color-on-primary-normal, var(--primary-color)); }
  .btn.plain:hover { background: color-mix(in srgb, var(--ha-color-on-primary-normal, var(--primary-color)) 10%, transparent); }
  .btn:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  /* ha-button-toggle-group, size "s" */
  .seg { display: inline-flex; gap: 1px; }
  .seg button { height: 32px; padding: 0 12px; border: 0; border-radius: 0; cursor: pointer; white-space: nowrap;
    font: 500 14px/14px var(--ha-font-family-body, Roboto, Noto, sans-serif);
    background: var(--ha-color-fill-primary-normal-resting, color-mix(in srgb, var(--primary-color) 15%, transparent)); color: var(--ha-color-on-primary-normal, var(--primary-color)); }
  .seg button:first-child { border-radius: 9999px 0 0 9999px; }
  .seg button:last-child { border-radius: 0 9999px 9999px 0; }
  .seg button.on { background: var(--ha-color-fill-primary-loud-resting, var(--primary-color)); color: var(--ha-color-on-primary-loud, #fff); cursor: default; }
  .seg button:not(.on):hover { background: color-mix(in srgb, var(--ha-color-on-primary-normal, var(--primary-color)) 12%, var(--ha-color-fill-primary-normal-resting, transparent)); }
  /* the action row stays at the top while the days scroll under it */
  .bar { display: flex; align-items: center; margin: 0 -16px 4px; padding: 0 4px; position: sticky; top: 0; z-index: 3;
    background: var(--surface); transition: box-shadow .15s; }
  .bar.stuck { box-shadow: 0 1px 0 var(--line), 0 4px 8px -4px rgba(0,0,0,.15); }
  .bar .spacer { flex: 1; }
  .tools { display: flex; position: relative; margin-left: auto; }
  @media (max-width: 600px) { .bar { margin: 0 -8px 4px; padding: 0; } }
  .pop { position: absolute; z-index: 5; top: calc(100% + 2px); right: 0; background: var(--surface); color: var(--primary-text-color);
    border: 1px solid var(--divider-color); border-radius: 8px; padding: 4px; min-width: 180px; white-space: nowrap;
    box-shadow: rgba(0,0,0,.1) 0 3px 6px -1px, rgba(0,0,0,.15) 0 8px 16px -2px; }
  .pop button { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 40px; padding: 7px 14px; border: 0; border-radius: 4px; background: transparent;
    color: inherit; font: 400 14px/16.8px var(--ha-font-family-body, Roboto, Noto, sans-serif); text-align: left; cursor: pointer; }
  .pop button:hover { background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); }
  .pop hr { border: 0; border-top: 1px solid var(--divider-color); margin: 4px 0; }
  .alert { border-radius: 8px; padding: 10px 14px; margin: 4px 0 8px; font-size: 14px;
    background: var(--ha-color-fill-danger-quiet-resting, color-mix(in srgb, var(--error-color, #db4437) 12%, transparent)); color: var(--ha-color-on-danger-normal, var(--error-color, #db4437)); }
  .alert.info { background: var(--ha-color-fill-primary-quiet-resting, color-mix(in srgb, var(--primary-color) 10%, transparent)); color: var(--primary-text-color); }
  .loading { padding: 32px 0; text-align: center; color: var(--secondary-text-color); }
  .day { margin-top: 8px; }
  .day:last-child { margin-bottom: 4px; }
  svg.plot { display: block; width: 100%; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; touch-action: pan-y; }
  svg.plot.grab { touch-action: none; }
  svg text { font-size: 11px; fill: var(--secondary-text-color); font-family: var(--ha-font-family-body, Roboto, Noto, sans-serif); }
  svg text.val { fill: var(--primary-text-color); font-size: 12px; font-weight: 500; }
  svg text.val.dflt { fill: var(--secondary-text-color); font-weight: 400; }
  svg text.sel { fill: var(--primary-text-color); font-weight: 600; }
  svg text.bg { fill: var(--disabled-text-color); font-size: 12px; font-weight: 500; }
  svg text.pill { fill: #fff; font-size: 12px; font-weight: 600; }
  svg line.tick { stroke: var(--secondary-text-color); stroke-width: 1; opacity: .6; }
  /* bands light up on hover like the automation editor's rows; only bands and handles take the pointer */
  svg rect.band { fill: transparent; cursor: pointer; }
  svg rect.band.on { cursor: default; }
  @media (hover: hover) { svg rect.band:not(.on):hover { fill: rgba(var(--rgb-primary-text-color, 33, 33, 33), .04); } }
  svg.plot * { pointer-events: none; }
  svg.plot rect.band, svg.plot .h, svg.plot .h * { pointer-events: auto; }
  .h { cursor: grab; touch-action: none; }
  .ro svg rect.band { cursor: default; }
`;

const MODES = (f) => ({
  all: [{ label: "Every day", days: [0, 1, 2, 3, 4, 5, 6] }],
  split: [{ label: "Weekdays", days: [0, 1, 2, 3, 4] }, { label: "Weekend", days: [5, 6] }],
  each: DAYS.map((_, i) => ({ label: f.dayLong(i), days: [i] })),
});

class ScheduleDialog extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.uid = "d" + Math.random().toString(36).slice(2, 8);
  }

  set hass(h) {
    this._hass = h;
  }
  get hass() {
    return this._hass;
  }

  // ---------------------------------------------------------------- lifecycle
  async open({ hass, entityId, title, showFade, raw, info, onClosed }) {
    Object.assign(this, { _hass: hass, entityId, name: title, showFade, onClosed });
    this.sc = scale(hass);
    this.f = formats(hass);
    this.modes = MODES(this.f);
    this.loading = true;
    this.editable = false;
    this.rows = [];
    this.mode = "all";
    this.undoStack = [];
    this.redoStack = [];
    this.sel = null;
    this.drag = null;
    this.menu = null;
    this.error = null;
    this.W = 600;
    const root = this.shadowRoot;
    root.innerHTML = `<style>${DIALOG_CSS}</style><dialog aria-label="${esc(title)}: comfort schedule">
      <div class="top"></div><div class="scroll"><div class="bar"></div><div class="msgs"></div><div class="rows"></div></div><div class="foot"></div></dialog>`;
    this.$ = (s) => root.querySelector(s);
    const dlg = this.$("dialog");
    dlg.style.cssText = fadeVars(!!hass.themes?.darkMode);
    dlg.addEventListener("cancel", (e) => {
      e.preventDefault(); // Esc: close the copy menu first; never throw edits away without the Cancel button
      if (this.menu) {
        this.menu = null;
        this.render();
      } else if (!this.dirty()) this.close(false);
    });
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg) {
        const r = dlg.getBoundingClientRect();
        const outside = e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
        if (outside && !this.dirty()) this.close(false);
      }
    });
    dlg.addEventListener("click", (e) => this.onClick(e));
    this.$(".scroll").addEventListener("scroll", () => this.markStuck(), { passive: true });
    this._ro = new ResizeObserver(() => {
      const w = this.$(".rows")?.clientWidth;
      if (w && Math.abs(w - this.W) > 1 && !this.drag) this.render();
    });
    this._ro.observe(this.$(".scroll"));
    dlg.showModal();
    this.render();
    await this.load(raw, info);
  }

  async load(raw, info) {
    const hass = this._hass, st = hass.states[this.entityId];
    try {
      info = info || (await fetchInfo(hass, this.entityId));
      this.info = info;
      // Editing goes through the helper's own storage (UI-created helpers, admins only); otherwise read-only.
      let item = null;
      this.readOnlyWhy = null;
      if (!st?.attributes?.editable) this.readOnlyWhy = "This schedule is defined in YAML, so it can only be changed there.";
      else if (!hass.user?.is_admin) this.readOnlyWhy = "Only administrators can change schedules.";
      else {
        const reg = await hass.callWS({ type: "config/entity_registry/get", entity_id: this.entityId });
        const list = await hass.callWS({ type: "schedule/list" });
        item = list.find((i) => i.id === reg.unique_id) || null;
        if (!item) this.readOnlyWhy = "This schedule couldn't be found in the helper settings.";
      }
      this.item = item;
      this.editable = !!item;
      const src = item || raw || (await fetchSchedule(hass, this.entityId));
      const week = weekBlocks(src, info);
      this.mode = DAYS.every((_, i) => same(week[i], week[0])) ? "all"
        : [1, 2, 3, 4].every((i) => same(week[i], week[0])) && same(week[5], week[6]) ? "split" : "each";
      this.rows = this.modes[this.mode].map((r) => clone(week[r.days[0]]));
      this.saved = this.snap();
    } catch (e) {
      this.error = `Couldn't load the schedule: ${e?.message || e}`;
    }
    this.loading = false;
    this.render();
  }

  close(saved) {
    this._ro?.disconnect();
    this.$("dialog")?.close();
    this.onClosed?.(saved);
  }

  dirty() {
    return !this.loading && this.editable && !same(this.saved, this.snap());
  }

  async save() {
    if (!this.editable || this.saving) return;
    this.saving = true;
    this.error = null;
    this.render();
    const pd = this.perDay(), info = this.info, item = this.item;
    const msg = { type: "schedule/update", schedule_id: item.id, name: item.name };
    if (item.icon) msg.icon = item.icon;
    DAYS.forEach((d, i) => (msg[d] = toHelper(pd[i], info)));
    try {
      await this._hass.callWS(msg);
      try {
        await this._hass.callWS({ type: "ac_optimiser/schedule_changed", entity_id: this.entityId });
      } catch (e) {
        /* the optimiser picks it up at its next schedule refresh anyway */
      }
      this.saving = false;
      this.close(true);
    } catch (e) {
      this.saving = false;
      this.error = `Couldn't save: ${e?.message || e}`;
      this.render();
    }
  }

  // ---------------------------------------------------------------- model
  snap() {
    return clone({ mode: this.mode, rows: this.rows });
  }
  commit(before) {
    if (!same(before, this.snap())) {
      this.undoStack.push(before);
      this.redoStack = [];
    }
  }
  restore(s) {
    this.mode = s.mode;
    this.rows = s.rows;
    this.sel = null;
  }
  perDay() {
    const out = [];
    this.modes[this.mode].forEach((r, i) => r.days.forEach((d) => (out[d] = clone(this.rows[i]))));
    return out;
  }
  setMode(mode) {
    if (mode === this.mode) return;
    const before = this.snap(), pd = this.perDay();
    this.mode = mode;
    this.rows = this.modes[mode].map((r) => clone(pd[r.days[0]]));
    this.sel = null;
    this.commit(before);
    this.render();
  }
  range() {
    if (this.drag?.range) return this.drag.range;
    const all = this.rows.flatMap((r) => r.flatMap((b) => [b.min, b.max]));
    let lo = Math.min(...all) - this.sc.pad, hi = Math.max(...all) + this.sc.pad;
    if (hi - lo < this.sc.span) {
      const p = (this.sc.span - (hi - lo)) / 2;
      lo -= p;
      hi += p;
    }
    return [lo, hi];
  }
  X(m) {
    return PAD + (m / 1440) * (this.W - 2 * PAD);
  }
  Y(v) {
    const [lo, hi] = this.range();
    return BOT - 8 - ((v - lo) / (hi - lo)) * (BOT - TOP - 16);
  }
  // The selected band's temperature handles: cool along the top of the plot, heat along the bottom, centred on
  // the band and kept inside the plot, a thin gap inside the selection outline.
  tempControls(blocks, sel) {
    const b = blocks[sel], cx = (this.X(b.start) + this.X(ends(blocks, sel))) / 2;
    const inset = 2 + PILL_GAP;
    const px = Math.max(PAD + inset, Math.min(this.W - PAD - inset - PILL_W, cx - PILL_W / 2));
    return [["t", b.max, "var(--cool)", TOP + inset + PILL_H / 2], ["b", b.min, "var(--heat)", BOT - inset - PILL_H / 2]].map(([which, v, color, y]) => ({ which, v, color, y, px }));
  }

  // ---------------------------------------------------------------- drawing
  svgRow(ri) {
    const blocks = this.rows[ri], W = this.W, interactive = this.editable;
    const X = (m) => this.X(m), Y = (v) => this.Y(v);
    const sel = interactive && this.sel && this.sel.row === ri ? this.sel.idx : null;
    const id = `${this.uid}-${ri}`, cid = `${id}-pc`;
    let s = `<defs>${fadeDefs(id)}</defs>`;
    s += `<rect x="${PAD}" y="${TOP}" width="${W - 2 * PAD}" height="${BOT - TOP}" rx="12" fill="var(--plot)"/>`;
    s += `<clipPath id="${cid}"><rect x="${PAD}" y="${TOP}" width="${W - 2 * PAD}" height="${BOT - TOP}" rx="12"/></clipPath>`;
    // just inside the 1px border: the temperature lines and fades end there, as on the card
    s += `<clipPath id="${id}-in"><rect x="${PAD + 1}" y="${TOP + 1}" width="${W - 2 * PAD - 2}" height="${BOT - TOP - 2}" rx="11"/></clipPath>`;
    if (interactive) blocks.forEach((b, i) => {
      const x0 = X(b.start), x1 = X(ends(blocks, i));
      s += `<rect class="band${i === sel ? " on" : ""}" x="${x0}" y="${TOP}" width="${x1 - x0}" height="${BOT - TOP}" clip-path="url(#${cid})"/>`;
    });
    s += `<rect x="${PAD + 0.5}" y="${TOP + 0.5}" width="${W - 2 * PAD - 1}" height="${BOT - TOP - 1}" rx="11.5" fill="none" stroke="var(--line)"/>`;
    // background: the day's name, and "now"
    const row = this.modes[this.mode][ri], label = row.label;
    const tc = sel === null ? [] : this.tempControls(blocks, sel);
    const tcBoxes = tc.map((c) => [c.px, c.px + PILL_W, c.y - PILL_H / 2, c.y + PILL_H / 2]);
    const labelBox = [PAD, PAD + 16 + label.length * 7, TOP, TOP + 20];
    const showLabel = tcBoxes.every(([a, b2, c, d]) => b2 < labelBox[0] || a > labelBox[1] || d < labelBox[2] || c > labelBox[3]);
    if (showLabel) s += `<text class="bg" x="${PAD + 8}" y="${TOP + 16}">${esc(label)}</text>`;
    const reserved = showLabel ? [labelBox] : [];
    const now = serverNow(this._hass);
    if (row.days.includes(now.wd)) {
      const nx = X(now.min);
      s += `<path d="M${nx - 5},${TOP} L${nx + 5},${TOP} L${nx},${TOP + 6} z" fill="var(--disabled-text-color)"/>`;
      const right = nx + 8 + 26 <= W - PAD - 4, tx = right ? nx + 8 : nx - 8;
      s += `<text class="bg" x="${tx}" y="${TOP + 12}" text-anchor="${right ? "start" : "end"}">now</text>`;
      reserved.push(right ? [nx - 6, tx + 26, TOP, TOP + 15] : [tx - 26, nx + 6, TOP, TOP + 15]);
    }
    s += `<g clip-path="url(#${id}-in)">`;
    if (this.showFade) blocks.forEach((b, i) => {
      if (isDefault(b, this.info)) return; // default-band times: dashed lines only
      const x0 = X(b.start), w = X(ends(blocks, i)) - x0;
      s += `<rect x="${x0}" y="${Y(b.min)}" width="${w}" height="${FADE_H}" fill="url(#${id}-gh)"/>`;
      s += `<rect x="${x0}" y="${Y(b.max) - FADE_H}" width="${w}" height="${FADE_H}" fill="url(#${id}-gc)"/>`;
    });
    // Midnight steps: the temperature this row continues from (the previous day's last band) and hands over to
    // (the next day's first band). A row can stand for several days, so span every neighbour.
    const pd = this.perDay();
    const around = (k, dir) => row.days.map((d) => {
      const nb = pd[(d + dir + 7) % 7];
      return dir < 0 ? nb[nb.length - 1][k] : nb[0][k];
    });
    const SW = 1.25;
    const edge = (x, own, vals) => {
      const lo = Math.min(own, ...vals), hi = Math.max(own, ...vals);
      if (lo === hi) return null;
      if (lo < own && own < hi) return { x, seg: `M${x},${Y(lo)} L${x},${Y(hi)}`, far: null };
      return { x, far: own === lo ? hi : lo };
    };
    const step = (k) => {
      const l = edge(X(0) + 1 + SW, blocks[0][k], around(k, -1)); // + 1: clear of the border
      const r = edge(X(1440) - 1 - SW, blocks[blocks.length - 1][k], around(k, 1));
      const pts = blocks.flatMap((b, i) => [[X(b.start), Y(b[k]), b], [X(ends(blocks, i)), Y(b[k]), b]]);
      if (l) pts[0][0] = l.x;
      if (r) pts[pts.length - 1][0] = r.x;
      if (l && l.far !== null) pts.unshift([l.x, Y(l.far), null]);
      if (r && r.far !== null) pts.push([r.x, Y(r.far), null]);
      return stepLines(pts, this.info, k === "max" ? "var(--cool)" : "var(--heat)", [l, r].filter((e) => e && e.seg).map((e) => e.seg));
    };
    s += step("max") + step("min") + "</g>";
    // The selected band's edge knobs: outside each edge unless that would hang off the row, then tucked inside;
    // if the two would overlap they shrink and stack (start edge above the middle, end edge below).
    const knobs = [];
    if (sel !== null) {
      const xs = X(blocks[sel].start), xe = X(ends(blocks, sel));
      const side = (x, dir) => (dir < 0 ? (x - KNOB_W < 1 ? 1 : -1) : (x + KNOB_W > W - 1 ? -1 : 1));
      if (sel > 0) knobs.push({ which: "l", x: xs, dir: side(xs, -1), arrow: -1 });
      if (sel < blocks.length - 1) knobs.push({ which: "r", x: xe, dir: side(xe, 1), arrow: 1 });
      knobs.forEach((k) => {
        k.x0 = k.dir < 0 ? k.x - KNOB_W : k.x;
        k.x1 = k.x0 + KNOB_W;
        k.cy = EY;
        k.r = KNOB_R;
      });
      if (knobs.length === 2 && knobs[0].x1 + 2 > knobs[1].x0) {
        knobs[0].r = knobs[1].r = KNOB_R_STACKED;
        knobs[0].cy = EY - KNOB_R_STACKED - 1;
        knobs[1].cy = EY + KNOB_R_STACKED + 1;
        knobs[0].hit = [knobs[0].cy - KNOB_R_STACKED - 4, EY];
        knobs[1].hit = [EY, knobs[1].cy + KNOB_R_STACKED + 4];
      }
    }
    const obstacles = knobs.map((k) => [k.x0, k.x1, k.cy - k.r, k.cy + k.r]).concat(tcBoxes);
    const clearOfKnobs = (cx, ty) => obstacles.every(([x0, x1, y0, y1]) => cx + 14 < x0 || cx - 14 > x1 || ty < y0 || ty - 11 > y1);
    blocks.forEach((b, i) => {
      const x0 = X(b.start), x1 = X(ends(blocks, i)), cx = (x0 + x1) / 2;
      if (x1 - x0 < 30 || i === sel) return;
      const fits = (ty) => ty - 11 >= TOP + 1 && ty + 2 <= BOT - 1 && reserved.every(([a, b2, c, d]) => cx + 14 < a || cx - 14 > b2 || ty < c || ty - 11 > d);
      const upOut = Y(b.max) - 5, downOut = Y(b.min) + 15;
      const ty1 = fits(upOut) ? upOut : Y(b.max) + 15, ty2 = fits(downOut) ? downOut : Y(b.min) - 5;
      const clash = Math.abs(ty1 - ty2) < 13; // pushed inside, the two can meet: then only the heat value shows
      const cls = isDefault(b, this.info) ? "val dflt" : "val";
      if (!clash && clearOfKnobs(cx, ty1)) s += `<text class="${cls}" x="${cx}" y="${ty1}" text-anchor="middle">${deg(b.max)}</text>`;
      if (clearOfKnobs(cx, ty2)) s += `<text class="${cls}" x="${cx}" y="${ty2}" text-anchor="middle">${deg(b.min)}</text>`;
    });
    s += this.timeLabels(blocks, sel, X);
    if (sel !== null) {
      const x0 = X(blocks[sel].start), x1 = X(ends(blocks, sel));
      // the temperature pills' rings first, so the selection outline runs unbroken over them
      tc.forEach(({ y, px }) => (s += `<rect x="${px}" y="${y - PILL_H / 2}" width="${PILL_W}" height="${PILL_H}" rx="${PILL_H / 2}" fill="none" stroke="var(--ring)" stroke-width="4"/>`));
      // Outline like a selected automation row (2px, inside the edge): both outlines stroked 4px and clipped to
      // the band's part of the rounded plot leave its inner 2px, following the corners near midnight.
      const scid = `${id}-sc`;
      s += `<clipPath id="${scid}"><rect x="${x0}" y="0" width="${x1 - x0}" height="${H}"/></clipPath>`;
      s += `<g clip-path="url(#${cid})"><g clip-path="url(#${scid})" fill="none" stroke="var(--accent)" stroke-width="4">
        <rect x="${PAD}" y="${TOP}" width="${W - 2 * PAD}" height="${BOT - TOP}" rx="12"/>
        <rect x="${x0}" y="${TOP - 4}" width="${x1 - x0}" height="${BOT - TOP + 8}"/></g></g>`;
      const knob = ({ x, which, dir, arrow, cy, r, hit }) => {
        const sq = KNOB_W - r, gx = x + (dir * (KNOB_W - 1)) / 2;
        const outline = dir < 0 ? `M${x},${cy - r} H${x - sq} A${r},${r} 0 0 0 ${x - sq},${cy + r} H${x}` : `M${x},${cy - r} H${x + sq} A${r},${r} 0 0 1 ${x + sq},${cy + r} H${x}`;
        const [hy0, hy1] = hit || [cy - r - 6, cy + r + 6];
        return `<g class="h" data-h="${which}"><rect x="${dir < 0 ? x - KNOB_W - 6 : x - 4}" y="${hy0}" width="${KNOB_W + 10}" height="${hy1 - hy0}" fill="transparent"/>
          <path d="${outline} Z" fill="var(--accent)"/><path d="${outline}" fill="none" stroke="var(--ring)" stroke-width="2"/>
          <path d="M${gx - arrow * 2},${cy - 5} l${arrow * 4},5 l${-arrow * 4},5" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></g>`;
      };
      knobs.forEach((k) => (s += knob(k)));
      tc.forEach(({ which, v, color, y, px }) => {
        const IS = 14, ix = px + PILL_W - 9 - IS, iy = y - IS / 2;
        s += `<g class="h" data-h="${which}"><rect x="${px - 6}" y="${y - PILL_H / 2 - 5}" width="${PILL_W + 12}" height="${PILL_H + 10}" fill="transparent"/>
          <rect x="${px}" y="${y - PILL_H / 2}" width="${PILL_W}" height="${PILL_H}" rx="${PILL_H / 2}" fill="${color}"/>
          <text class="pill" x="${px + 10}" y="${y + 4}">${v.toFixed(1)}°</text>
          <path transform="translate(${ix},${iy}) scale(${IS / 24})" d="${MDI[which === "t" ? "snowflake" : "fire"]}" fill="#fff"/></g>`;
      });
    }
    return s;
  }

  timeLabels(blocks, sel, X) {
    const W = this.W, y = H - 5, placed = [], out = [], fmt = this.f.time;
    const wOf = (m) => fmt(m).length * 6.2;
    const free = ([a, b]) => placed.every(([c, d]) => b + 4 <= c || a >= d + 4);
    const put = (m, left, cls, force) => {
      const LW = wOf(m), l = Math.max(0, Math.min(W - LW, left)), bx = [l, l + LW];
      if (!force && !free(bx)) return;
      placed.push(bx);
      out.push(`<text class="${cls}" x="${l}" y="${y}">${esc(fmt(m))}</text>`);
      if (cls !== "sel" && m > 0 && m < 1440) out.push(`<line class="tick" x1="${X(m)}" x2="${X(m)}" y1="${BOT - 5}" y2="${BOT}"/>`);
    };
    const centred = (m) => X(m) - wOf(m) / 2;
    if (sel !== null) {
      // the selected band's edges always show: centred on the edge, or just outside it when the band is short
      const a = blocks[sel].start, b = ends(blocks, sel), xa = X(a), xb = X(b);
      const short = a > 0 && b < 1440 && xb - xa < (wOf(a) + wOf(b)) / 2 + 4;
      const clamp = (l, m) => Math.max(0, Math.min(W - wOf(m), l));
      let la = clamp(short ? xa - 3 - wOf(a) : centred(a), a), lb = clamp(short ? xb + 3 : centred(b), b);
      if (a > 0 && b < 1440 && la + wOf(a) + 4 > lb) {
        if (la === 0) lb = la + wOf(a) + 4;
        else la = lb - 4 - wOf(a);
      }
      if (a > 0) put(a, la, "sel", true);
      if (b < 1440) put(b, lb, "sel", true);
      if (a === 0) put(0, 0, "sel", false);
      if (b === 1440) put(1440, W - wOf(1440), "sel", false);
    }
    blocks.slice(1).forEach((bl) => put(bl.start, centred(bl.start), "", false));
    [360, 720, 1080].forEach((m) => put(m, centred(m), "", false));
    return out.join("");
  }

  // ---------------------------------------------------------------- interaction
  attach(svg, ri) {
    let down = null;
    const pt = (e) => {
      const r = svg.getBoundingClientRect();
      return { x: ((e.clientX - r.left) / r.width) * this.W, y: ((e.clientY - r.top) / r.height) * H };
    };
    const minAt = (x) => ((x - PAD) / (this.W - 2 * PAD)) * 1440;
    svg.addEventListener("pointerdown", (e) => {
      if (!this.editable || this.saving) return;
      const p = pt(e), h = e.target.closest("[data-h]");
      down = { ...p };
      svg.setPointerCapture(e.pointerId);
      if (h && this.sel && this.sel.row === ri) {
        const b = this.rows[ri][this.sel.idx], hh = h.dataset.h;
        const anchor = hh === "l" ? this.X(b.start) : hh === "r" ? this.X(ends(this.rows[ri], this.sel.idx)) : this.Y(hh === "t" ? b.max : b.min);
        this.drag = { h: hh, before: this.snap(), range: this.range(), off: (hh === "l" || hh === "r" ? p.x : p.y) - anchor };
        svg.innerHTML = this.svgRow(ri);
      }
    });
    svg.addEventListener("pointermove", (e) => {
      if (!down || !this.drag) return;
      e.preventDefault();
      const q = pt(e), blocks = this.rows[ri], i = this.sel.idx, b = blocks[i], sc = this.sc;
      const p = this.drag.h === "l" || this.drag.h === "r" ? { x: q.x - this.drag.off, y: q.y } : { x: q.x, y: q.y - this.drag.off };
      const [lo, hi] = this.drag.range;
      const valAt = (y) => lo + ((BOT - 8 - y) / (BOT - TOP - 16)) * (hi - lo);
      const snapT = (m) => Math.round(m / SNAP) * SNAP, snapV = (v) => Math.round(v / sc.step) * sc.step;
      if (this.drag.h === "l") b.start = Math.max(blocks[i - 1].start + MIN_BLOCK, Math.min(ends(blocks, i) - MIN_BLOCK, snapT(minAt(p.x))));
      if (this.drag.h === "r") blocks[i + 1].start = Math.max(b.start + MIN_BLOCK, Math.min(ends(blocks, i + 1) - MIN_BLOCK, snapT(minAt(p.x))));
      if (this.drag.h === "t") b.max = Math.max(b.min + sc.step, Math.min(sc.tMax, snapV(valAt(p.y))));
      if (this.drag.h === "b") b.min = Math.min(b.max - sc.step, Math.max(sc.tMin, snapV(valAt(p.y))));
      svg.innerHTML = this.svgRow(ri);
    });
    const up = (e, cancelled) => {
      if (!down) return;
      const p = pt(e), moved = Math.hypot(p.x - down.x, p.y - down.y);
      if (this.drag) {
        const before = this.drag.before;
        this.drag = null;
        this.commit(before);
        this.render();
      } else if (!cancelled && moved < 8 && this.editable) {
        const m = minAt(down.x), blocks = this.rows[ri];
        const idx = blocks.findLastIndex((b) => b.start <= m);
        const again = this.sel && this.sel.row === ri && this.sel.idx === idx;
        this.sel = again ? null : { row: ri, idx: Math.max(0, idx) };
        this.menu = null;
        this.render();
      }
      down = null;
    };
    svg.addEventListener("pointerup", (e) => up(e, false));
    svg.addEventListener("pointercancel", (e) => up(e, true));
    svg.addEventListener("contextmenu", (e) => e.preventDefault());
  }

  split() {
    const { row, idx } = this.sel, blocks = this.rows[row], b = blocks[idx], end = ends(blocks, idx);
    const at = Math.round((b.start + end) / 2 / SNAP) * SNAP;
    if (at - b.start < MIN_BLOCK || end - at < MIN_BLOCK) return;
    const before = this.snap();
    blocks.splice(idx + 1, 0, { ...clone(b), start: at });
    this.commit(before);
    this.render();
  }
  // Back to the optimiser's default band: the block's own min/max go (other data stays), so once saved those
  // times follow the default band again, and an otherwise empty block becomes uncovered time.
  resetBand() {
    const { row, idx } = this.sel, b = this.rows[row][idx], before = this.snap();
    b.min = this.info.default_low;
    b.max = this.info.default_high;
    b.fill = true;
    if (b.data) {
      const { min, max, ...rest } = b.data;
      b.data = Object.keys(rest).length ? rest : null;
    }
    this.commit(before);
    this.render();
  }
  deleteBand() {
    const { row, idx } = this.sel, blocks = this.rows[row];
    if (blocks.length < 2) return;
    const before = this.snap();
    blocks.splice(idx, 1);
    blocks[0].start = 0;
    this.sel = { row, idx: Math.max(0, idx - 1) };
    this.commit(before);
    this.render();
  }
  copyTo(days) {
    const before = this.snap(), src = this.rows[this.sel.row];
    this.modes[this.mode].forEach((r, i) => {
      if (i !== this.sel.row && r.days.some((d) => days.includes(d))) this.rows[i] = clone(src);
    });
    this.menu = null;
    this.commit(before);
    this.render();
  }
  copyTargets() {
    const me = this.modes[this.mode][this.sel.row], all = [0, 1, 2, 3, 4, 5, 6], wk = [0, 1, 2, 3, 4], we = [5, 6];
    if (this.mode === "split") return [me.days.length === 5 ? ["Weekend", we] : ["Weekdays", wk]];
    if (this.mode === "each") return [["Every day", all], ["Weekdays", wk], ["Weekend", we], null, ...all.filter((d) => d !== me.days[0]).map((d) => [this.f.dayLong(d), [d]])];
    return [];
  }

  onClick(e) {
    const t = e.target;
    const a = t.closest("[data-a]")?.dataset.a, m = t.closest("[data-mode]")?.dataset.mode, c = t.closest("[data-copy]")?.dataset.copy;
    if (m && this.editable) {
      this.menu = null;
      return m === this.mode ? this.render() : this.setMode(m);
    }
    if (c) return this.copyTo(c.split(",").map(Number));
    if (a === "undo" && this.undoStack.length) {
      this.redoStack.push(this.snap());
      this.restore(this.undoStack.pop());
    } else if (a === "redo" && this.redoStack.length) {
      this.undoStack.push(this.snap());
      this.restore(this.redoStack.pop());
    } else if (a === "close" || a === "cancel") return this.close(false);
    else if (a === "save") return this.save();
    else if (a === "split") return this.split();
    else if (a === "delete") return this.deleteBand();
    else if (a === "reset") return this.resetBand();
    else if (a === "copy") this.menu = this.menu === "copy" ? null : "copy";
    else if (this.menu && !t.closest(".pop")) this.menu = null;
    else return;
    this.render();
  }

  markStuck() {
    const bar = this.$(".bar"), scroll = this.$(".scroll");
    bar?.classList.toggle("stuck", !!scroll && scroll.scrollTop > 0);
  }

  render() {
    if (!this.$) return;
    const ib = (a, label, d, on = true) => `<button class="ib" data-a="${a}" title="${label}" aria-label="${label}" ${on ? "" : "disabled"}>${svgIcon(d)}</button>`;
    const ed = this.editable && !this.loading;
    const seg = ed ? `<div class="seg" role="radiogroup" aria-label="Days">${Object.entries(MODE_LABEL).map(([k, t]) =>
      `<button role="radio" aria-checked="${k === this.mode}" class="${k === this.mode ? "on" : ""}" data-mode="${k}">${t}</button>`).join("")}</div>` : "";
    this.$(".top").innerHTML = `${ib("close", "Close", MDI.close)}<div class="title">${esc(this.name)}</div>${seg}`;

    const bar = this.$(".bar");
    if (ed) {
      const has = !!this.sel, blocks = has ? this.rows[this.sel.row] : null;
      const canSplit = has && ends(blocks, this.sel.idx) - blocks[this.sel.idx].start >= 2 * MIN_BLOCK;
      const menu = this.menu === "copy" && has
        ? `<div class="pop" role="menu">${this.copyTargets().map((t) => (t ? `<button role="menuitem" data-copy="${t[1].join(",")}">${esc(t[0])}</button>` : "<hr>")).join("")}</div>` : "";
      bar.style.display = "";
      bar.innerHTML = `${ib("undo", "Undo", MDI.undo, this.undoStack.length > 0)}${ib("redo", "Redo", MDI.redo, this.redoStack.length > 0)}
        <div class="spacer"></div>
        <div class="tools">${ib("split", "Split", MDI.split, canSplit)}${ib("reset", "Reset to the default band", MDI.restore, has && !isDefault(blocks[this.sel.idx], this.info))}${ib("delete", "Delete", MDI.delete, has && blocks.length > 1)}${ib("copy", "Copy to", MDI.copy, has && this.mode !== "all")}${menu}</div>`;
    } else {
      bar.style.display = "none";
      bar.innerHTML = "";
    }

    const msgs = [];
    if (this.error) msgs.push(`<div class="alert" role="alert">${esc(this.error)}</div>`);
    if (!this.loading && this.readOnlyWhy) msgs.push(`<div class="alert info">${esc(this.readOnlyWhy)}</div>`);
    this.$(".msgs").innerHTML = msgs.join("");

    const rowsEl = this.$(".rows");
    rowsEl.classList.toggle("ro", !this.editable);
    if (this.loading) rowsEl.innerHTML = `<div class="loading">Loading…</div>`;
    else {
      this.W = Math.max(280, Math.round(rowsEl.clientWidth || 600));
      rowsEl.innerHTML = "";
      this.rows.forEach((_, ri) => {
        const d = document.createElement("div");
        d.className = "day";
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("class", "plot" + (ed && this.sel && this.sel.row === ri ? " grab" : ""));
        svg.setAttribute("viewBox", `0 0 ${this.W} ${H}`);
        svg.setAttribute("role", "img");
        svg.setAttribute("aria-label", this.modes[this.mode][ri].label);
        svg.innerHTML = this.svgRow(ri);
        this.attach(svg, ri);
        d.appendChild(svg);
        rowsEl.appendChild(d);
      });
    }

    this.$(".foot").innerHTML = ed
      ? `<button class="btn plain" data-a="cancel">Cancel</button><button class="btn accent" data-a="save" ${this.dirty() && !this.saving ? "" : "disabled"}>${this.saving ? "Saving…" : "Save"}</button>`
      : `<button class="btn plain" data-a="close">Close</button>`;
    this.markStuck();
  }
}

if (!customElements.get(DIALOG_TAG)) customElements.define(DIALOG_TAG, ScheduleDialog);
if (!customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, ScheduleCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CARD_TAG,
    name: "Comfort schedule",
    description: "What a comfort schedule (min/max bands) has just done and will do next. Tap to edit the week.",
    preview: true,
    documentationURL: "https://github.com/othrayte/ha-ac-optimiser#comfort-schedule-card",
    // Offered in "Add to dashboard" > "By entity" when a schedule is picked.
    getEntitySuggestion: (hass, entityId) =>
      entityId.startsWith("schedule.") ? { config: { type: `custom:${CARD_TAG}`, entity: entityId } } : null,
  });
}
