// AC Optimiser: the optimiser card and the room card.
//
// Both draw the optimiser's timeline (what it decided, what the heads did and why) for the last hours and its
// prediction for the next few, from `ac_optimiser/timeline`. Meaning is carried by colour, icons and chart
// marks; the words are in tooltips (hover, or tap on a touch screen). No build step and no dependencies;
// colours come from the active HA theme.
//
//   type: custom:ac-optimiser-room-card
//   entity: sensor.living_room_comfort_target   # any of a room's AC Optimiser entities
//   name: Living Room                            # default: the room's name
//   hours_back: 6
//   hours_ahead: 3
//
//   type: custom:ac-optimiser-card
//   entity: sensor.ac_optimiser_decision         # any AC Optimiser entity
//   name: AC Optimiser
//   hours_back: 24
//   hours_ahead: 6
//
// Timeline point keys are documented in core/timeline.py.

const ROOM_TAG = "ac-optimiser-room-card";
const OPT_TAG = "ac-optimiser-card";

const MDI = {
  snowflake: "M20.79,13.95L18.46,14.57L16.46,13.44V10.56L18.46,9.43L20.79,10.05L21.31,8.12L19.54,7.65L20,5.88L18.07,5.36L17.45,7.69L15.45,8.82L13,7.38V5.12L14.71,3.41L13.29,2L12,3.29L10.71,2L9.29,3.41L11,5.12V7.38L8.5,8.82L6.5,7.69L5.92,5.36L4,5.88L4.47,7.65L2.7,8.12L3.22,10.05L5.55,9.43L7.55,10.56V13.45L5.55,14.58L3.22,13.96L2.7,15.89L4.47,16.36L4,18.12L5.93,18.64L6.55,16.31L8.55,15.18L11,16.62V18.88L9.29,20.59L10.71,22L12,20.71L13.29,22L14.7,20.59L13,18.88V16.62L15.5,15.17L17.5,16.3L18.12,18.63L20,18.12L19.53,16.35L21.3,15.88L20.79,13.95M9.5,10.56L12,9.11L14.5,10.56V13.44L12,14.89L9.5,13.44V10.56Z",
  fire: "M17.66 11.2C17.43 10.9 17.15 10.64 16.89 10.38C16.22 9.78 15.46 9.35 14.82 8.72C13.33 7.26 13 4.85 13.95 3C13 3.23 12.17 3.75 11.46 4.32C8.87 6.4 7.85 10.07 9.07 13.22C9.11 13.32 9.15 13.42 9.15 13.55C9.15 13.77 9 13.97 8.8 14.05C8.57 14.15 8.33 14.09 8.14 13.93C8.08 13.88 8.04 13.83 8 13.76C6.87 12.33 6.69 10.28 7.45 8.64C5.78 10 4.87 12.3 5 14.47C5.06 14.97 5.12 15.47 5.29 15.97C5.43 16.57 5.7 17.17 6 17.7C7.08 19.43 8.95 20.67 10.96 20.92C13.1 21.19 15.39 20.8 17.03 19.32C18.86 17.66 19.5 15 18.56 12.72L18.43 12.46C18.22 12 17.66 11.2 17.66 11.2M14.5 17.5C14.22 17.74 13.76 18 13.4 18.1C12.28 18.5 11.16 17.94 10.5 17.28C11.69 17 12.4 16.12 12.61 15.23C12.78 14.43 12.46 13.77 12.33 13C12.21 12.26 12.23 11.63 12.5 10.94C12.69 11.32 12.89 11.7 13.13 12C13.9 13 15.11 13.44 15.37 14.8C15.41 14.94 15.43 15.08 15.43 15.23C15.46 16.05 15.1 16.95 14.5 17.5H14.5Z",
  waterPercent: "M12,3.25C12,3.25 6,10 6,14C6,17.32 8.69,20 12,20A6,6 0 0,0 18,14C18,10 12,3.25 12,3.25M14.47,9.97L15.53,11.03L9.53,17.03L8.47,15.97M9.75,10A1.25,1.25 0 0,1 11,11.25A1.25,1.25 0 0,1 9.75,12.5A1.25,1.25 0 0,1 8.5,11.25A1.25,1.25 0 0,1 9.75,10M14.25,14.5A1.25,1.25 0 0,1 15.5,15.75A1.25,1.25 0 0,1 14.25,17A1.25,1.25 0 0,1 13,15.75A1.25,1.25 0 0,1 14.25,14.5Z",
  lightning: "M11 15H6L13 1V9H18L11 23V15Z",
  timerSand: "M6,2V8H6V8L10,12L6,16V16H6V22H18V16H18V16L14,12L18,8V8H18V2H6M16,16.5V20H8V16.5L12,12.5L16,16.5M12,11.5L8,7.5V4H16V7.5L12,11.5Z",
  clockFast: "M15,4A8,8 0 0,1 23,12A8,8 0 0,1 15,20A8,8 0 0,1 7,12A8,8 0 0,1 15,4M15,6A6,6 0 0,0 9,12A6,6 0 0,0 15,18A6,6 0 0,0 21,12A6,6 0 0,0 15,6M14,8H15.5V11.78L17.83,14.11L16.77,15.17L14,12.4V8M2,18A1,1 0 0,1 1,17A1,1 0 0,1 2,16H5.83C6.14,16.71 6.54,17.38 7,18H2M3,13A1,1 0 0,1 2,12A1,1 0 0,1 3,11H5.05L5,12L5.05,13H3M4,8A1,1 0 0,1 3,7A1,1 0 0,1 4,6H7C6.54,6.62 6.14,7.29 5.83,8H4Z",
  eye: "M12,9A3,3 0 0,1 15,12A3,3 0 0,1 12,15A3,3 0 0,1 9,12A3,3 0 0,1 12,9M12,4.5C17,4.5 21.27,7.61 23,12C21.27,16.39 17,19.5 12,19.5C7,19.5 2.73,16.39 1,12C2.73,7.61 7,4.5 12,4.5M3.18,12C4.83,15.36 8.24,17.5 12,17.5C15.76,17.5 19.17,15.36 20.82,12C19.17,8.64 15.76,6.5 12,6.5C8.24,6.5 4.83,8.64 3.18,12Z",
  arrowUp: "M15,20H9V12H4.16L12,4.16L19.84,12H15V20Z",
  arrowDown: "M9,4H15V12H19.84L12,19.84L4.16,12H9V4Z",
  robot: "M17.5 15.5C17.5 16.61 16.61 17.5 15.5 17.5S13.5 16.61 13.5 15.5 14.4 13.5 15.5 13.5 17.5 14.4 17.5 15.5M8.5 13.5C7.4 13.5 6.5 14.4 6.5 15.5S7.4 17.5 8.5 17.5 10.5 16.61 10.5 15.5 9.61 13.5 8.5 13.5M23 15V18C23 18.55 22.55 19 22 19H21V20C21 21.11 20.11 22 19 22H5C3.9 22 3 21.11 3 20V19H2C1.45 19 1 18.55 1 18V15C1 14.45 1.45 14 2 14H3C3 10.13 6.13 7 10 7H11V5.73C10.4 5.39 10 4.74 10 4C10 2.9 10.9 2 12 2S14 2.9 14 4C14 4.74 13.6 5.39 13 5.73V7H14C17.87 7 21 10.13 21 14H22C22.55 14 23 14.45 23 15M21 16H19V14C19 11.24 16.76 9 14 9H10C7.24 9 5 11.24 5 14V16H3V17H5V20H19V17H21V16Z",
  pause: "M14,19H18V5H14M6,19H10V5H6V19Z",
  homeThermometer: "M19 8C20.11 8 21 8.9 21 10V16.76C21.61 17.31 22 18.11 22 19C22 20.66 20.66 22 19 22C17.34 22 16 20.66 16 19C16 18.11 16.39 17.31 17 16.76V10C17 8.9 17.9 8 19 8M19 9C18.45 9 18 9.45 18 10V11H20V10C20 9.45 19.55 9 19 9M12 5.69L7 10.19V18H14.1L14 19L14.1 20H5V12H2L12 3L16.4 6.96C15.89 7.4 15.5 7.97 15.25 8.61L12 5.69Z",
  fan: "M12,11A1,1 0 0,0 11,12A1,1 0 0,0 12,13A1,1 0 0,0 13,12A1,1 0 0,0 12,11M12.5,2C17,2 17.11,5.57 14.75,6.75C13.76,7.24 13.32,8.29 13.13,9.22C13.61,9.42 14.03,9.73 14.35,10.13C18.05,8.13 22.03,8.92 22.03,12.5C22.03,17 18.46,17.1 17.28,14.73C16.78,13.74 15.72,13.3 14.79,13.11C14.59,13.59 14.28,14 13.88,14.34C15.87,18.03 15.08,22 11.5,22C7,22 6.91,18.42 9.27,17.24C10.25,16.75 10.69,15.71 10.89,14.79C10.4,14.59 9.97,14.27 9.65,13.87C5.96,15.85 2,15.07 2,11.5C2,7 5.56,6.89 6.74,9.26C7.24,10.25 8.29,10.68 9.22,10.87C9.41,10.39 9.73,9.97 10.14,9.65C8.15,5.96 8.94,2 12.5,2Z",
  plug: "M16 7V3H14V7H10V3H8V7C7 7 6 8 6 9V14.5L9.5 18V21H14.5V18L18 14.5V9C18 8 17 7 16 7M16 13.67L13.09 16.59L12.67 17H11.33L10.92 16.59L8 13.67V9.09C8 9.06 8.06 9 8.09 9H15.92C15.95 9 16 9.06 16 9.09V13.67Z",
  homeImport: "M15 13L11 17V14H2V12H11V9L15 13M5 20V16H7V18H17V10.19L12 5.69L7.21 10H4.22L12 3L22 12H19V20H5Z",
  thermostat: "M16.95,16.95L14.83,14.83C15.55,14.1 16,13.1 16,12C16,11.26 15.79,10.57 15.43,10L17.6,7.81C18.5,9 19,10.43 19,12C19,13.93 18.22,15.68 16.95,16.95M12,5C13.57,5 15,5.5 16.19,6.4L14,8.56C13.43,8.21 12.74,8 12,8A4,4 0 0,0 8,12C8,13.1 8.45,14.1 9.17,14.83L7.05,16.95C5.78,15.68 5,13.93 5,12A7,7 0 0,1 12,5M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12C22,6.47 17.5,2 12,2Z",
  sunSnowflake: "M12.92 1.58L11.18 2.58L12.39 4.67L11.8 6.85L9 7.6L7.38 6L7.42 3.59L5.43 3.59L5.43 5.42L3.59 5.42L3.6 7.42L6 7.42L7.65 9.03L6.9 11.82L4.68 12.4L2.59 11.2L1.59 12.93L3.17 13.84L2.26 15.42L4 16.42L5.19 14.33L7.42 13.75L7.92 14.26L9.32 12.86L8.78 12.32L9.53 9.54L12.32 8.78L12.85 9.32L14.26 7.91L13.73 7.37L14.32 5.19L16.41 4L15.41 2.25L13.83 3.16L12.92 1.58M20.72 4L4 20.72L5.27 22L10.16 17.11C10.63 17.43 11.15 17.68 11.71 17.83C14.38 18.55 17.12 16.96 17.83 14.29C18.22 12.86 17.93 11.36 17.11 10.16L22 5.27L20.72 4M18.74 9C19.18 9.63 19.53 10.38 19.75 11.19C19.97 12 20.03 12.81 19.96 13.61L22.65 10.41L18.74 9M19.32 15.95C19 16.67 18.5 17.35 17.93 17.94C17.34 18.53 16.66 19 15.96 19.34L20.05 20.06L19.32 15.95M9 18.71L10.41 22.66L13.59 19.95C12.81 20 12 19.97 11.19 19.76C10.36 19.54 9.62 19.17 9 18.71Z",
};

// ------------------------------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const num = (v) => (v == null ? "–" : Number.isInteger(v) ? String(v) : (Math.round(v * 10) / 10).toFixed(1).replace(/\.0$/, ""));
const deg = (v) => `${num(v)}°`;
const htmlIcon = (d, fill = "currentColor", size = 24) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true"><path fill="${fill}" d="${d}"/></svg>`;
const icon = (d, cx, cy, size, fill, tip = "") =>
  `<g transform="translate(${cx - size / 2},${cy - size / 2}) scale(${size / 24})"${tip ? ` data-tip="${esc(tip)}"` : ' pointer-events="none"'}><rect width="24" height="24" fill="transparent"/><path d="${d}" fill="${fill}"/></g>`;
const stripes = (id, c) => `<pattern id="${id}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="6" fill="${c}"/></pattern>`;
const join = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`);

const COL = {
  cool: "var(--state-climate-cool-color, #2196f3)",
  heat: "var(--state-climate-heat-color, #ff6f22)",
  dry: "var(--state-climate-dry-color, #ff9800)",
  heat_cool: "var(--state-climate-heat-cool-color, #ffc107)",
  fan_only: "var(--state-climate-fan-only-color, #00bcd4)",
  free: "var(--green-color, #4caf50)",
  pre: "var(--deep-purple-color, #6e41ab)",
  hold: "rgba(var(--rgb-primary-text-color, 33, 33, 33), .14)",
  track: "rgba(var(--rgb-primary-text-color, 33, 33, 33), .06)",
  faint: "rgba(var(--rgb-primary-text-color, 33, 33, 33), .08)",
};
const MODE_ICON = { cool: MDI.snowflake, heat: MDI.fire, dry: MDI.waterPercent, heat_cool: MDI.sunSnowflake, fan_only: MDI.fan };
const VERB = { cool: "Cooling", heat: "Heating", dry: "Drying", heat_cool: "Heat/cool", fan_only: "Fan" };
const RUNNING = ["cool", "heat", "dry", "heat_cool", "fan_only"];
const AC_ICON = { dry: MDI.waterPercent, fan_only: MDI.fan, free: MDI.lightning, pre: MDI.clockFast, hold: MDI.timerSand };
const WAIT = { waiting: (w) => `Waiting to ${w}`, lockout: () => "Lockout", control_off: () => "Active control off", paused: () => "Paused after a manual change" };
const ENERGY = {
  curtailed: "Free energy: solar curtailed", exporting: "Exporting solar", importing: "Grid import",
  battery_charging: "Battery charging", battery_discharging: "Battery supplying the house", balanced: "Balanced",
};
const ENERGY_COLOUR = {
  curtailed: "var(--energy-solar-color, #ff9800)", exporting: "var(--energy-grid-return-color, #8353d1)",
  importing: "var(--energy-grid-consumption-color, #488fc2)", battery_charging: "var(--energy-battery-in-color, #f06292)",
  battery_discharging: "var(--energy-battery-out-color, #4db6ac)",
};

// What a head did at a point: the commanded mode while the optimiser is in control, otherwise what the head
// reported. (The head's state is read before the command is sent, so it lags a cycle while in control.)
const shown = (p, c) => (c === "active" ? p.m || "off" : p.hm || "off");

// Wall-clock in the HA server's time zone, in the user's 12/24 h format.
function clock(hass) {
  const loc = hass?.locale || {};
  const lang = loc.time_format === "system" ? undefined : loc.language || hass?.language;
  let h12;
  if (loc.time_format === "12") h12 = true;
  else if (loc.time_format === "24") h12 = false;
  else h12 = ["h11", "h12"].includes(new Intl.DateTimeFormat(lang, { hour: "numeric" }).resolvedOptions().hourCycle);
  const opts = { hour: h12 ? "numeric" : "2-digit", minute: "2-digit", hourCycle: h12 ? "h12" : "h23" };
  let fmt, parts;
  try {
    fmt = new Intl.DateTimeFormat(lang, { ...opts, timeZone: hass?.config?.time_zone });
    parts = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: hass?.config?.time_zone });
  } catch (e) {
    fmt = new Intl.DateTimeFormat(lang, opts);
    parts = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  }
  return {
    label: (t) => fmt.format(new Date(t * 1000)),
    // minutes since local midnight at unix time t
    minutes: (t) => {
      const p = parts.formatToParts(new Date(t * 1000));
      const get = (k) => Number(p.find((x) => x.type === k)?.value);
      return (get("hour") % 24) * 60 + get("minute");
    },
  };
}

// Consecutive points with the same key -> [start, end, key, first point]. Each point lasts until the next one
// (the last until `end`); a point more than `gap` seconds before the next ends early, leaving a gap (an outage,
// not a missed cycle or a restart).
const GAP = 3600;
function runs(points, key, end, gap = GAP) {
  const out = [];
  points.forEach((p, i) => {
    const next = i + 1 < points.length ? points[i + 1].t : end;
    const e = Math.min(next, p.t + gap);
    const k = key(p, i);
    const last = out[out.length - 1];
    if (last && last[2] === k && last[1] === p.t) last[1] = e;
    else out.push([p.t, e, k, p]);
  });
  return out;
}

// A row of blocks, square where they touch and rounded at the ends of each touching group.
// blocks: [x0, x1, attrs, solid] in pixels; solid blocks overlap the next by half a pixel to hide seams.
function blockRow(blocks, y, h, rx, id) {
  const groups = [];
  for (const [x0, x1] of [...blocks].sort((p, q) => p[0] - q[0])) {
    const g = groups[groups.length - 1];
    if (g && x0 <= g[1] + 1) g[1] = Math.max(g[1], x1);
    else groups.push([x0, x1]);
  }
  return groups.map(([g0, g1], i) => {
    let s = `<clipPath id="${id}${i}"><rect x="${g0}" y="${y}" width="${g1 - g0}" height="${h}" rx="${rx}"/></clipPath><g clip-path="url(#${id}${i})">`;
    for (const [x0, x1, attrs, solid] of blocks) if (x0 < g1 && x1 > g0)
      s += `<rect x="${x0}" y="${y}" width="${x1 - x0 + (solid ? 0.5 : 0)}" height="${h}" ${attrs}/>`;
    return `${s}</g>`;
  }).join("");
}

// Gradients for the fades beside a band edge, light and dark strengths like the schedule card.
const fadeVars = (dark) => `--acs-fade-a0: ${dark ? 0.4 : 0.3}; --acs-fade-a1: ${dark ? 0.22 : 0.17};`;
const grad = (id, c, up) =>
  `<linearGradient id="${id}" x1="0" x2="0" ${up ? 'y1="1" y2="0"' : 'y1="0" y2="1"'}><stop offset="0" stop-color="${c}" style="stop-opacity: var(--acs-fade-a0)"/><stop offset=".4" stop-color="${c}" style="stop-opacity: var(--acs-fade-a1)"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></linearGradient>`;
const maskGrad = (id, up) =>
  `<linearGradient id="${id}" x1="0" x2="0" ${up ? 'y1="1" y2="0"' : 'y1="0" y2="1"'}><stop offset="0" stop-color="#fff" stop-opacity=".55"/><stop offset=".4" stop-color="#fff" stop-opacity=".3"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>`;
const FADE = 15;

// "now" on the card's bottom edge, as on the schedule card; the triangle runs 1px past it so no gap shows.
function nowMark(nx, Hh, W) {
  const right = nx + 8 + 26 <= W - 6;
  return {
    svg: `<path d="M${nx - 5.8},${Hh + 1} L${nx + 5.8},${Hh + 1} L${nx},${Hh - 6} z" fill="var(--disabled-text-color)"/>`
      + `<text class="now" x="${right ? nx + 8 : nx - 8}" y="${Hh - 3}" text-anchor="${right ? "start" : "end"}">now</text>`,
    left: right ? nx - 7 : nx - 8 - 24,
    right: right ? nx + 8 + 24 : nx + 7,
  };
}

// One tooltip for the whole page, on document.body so no card's overflow or transform clips it.
function tooltip() {
  let el = document.getElementById("ac-optimiser-tip");
  if (!el) {
    el = document.createElement("div");
    el.id = "ac-optimiser-tip";
    el.setAttribute("role", "tooltip");
    el.style.cssText = "position:fixed;z-index:9999;max-width:260px;padding:6px 10px;border-radius:4px;background:#616161;color:#fff;"
      + "font:12px/16px var(--ha-font-family-body, Roboto, Noto, sans-serif);pointer-events:none;opacity:0;transition:opacity .1s;";
    document.body.appendChild(el);
  }
  return el;
}
const valueAt = (pts, x) => {
  for (let i = 1; i < pts.length; i++) {
    if (x <= pts[i][0]) {
      const [x0, v0] = pts[i - 1], [x1, v1] = pts[i];
      return x1 === x0 ? v1 : v0 + ((v1 - v0) * (x - x0)) / (x1 - x0);
    }
  }
  return pts[pts.length - 1][1];
};

const CSS = `
  :host { display: block; }
  ha-card { position: relative; overflow: hidden; height: 100%; display: flex; flex-direction: column; }
  .header { display: flex; align-items: center; gap: 8px; padding: 8px 16px 0; }
  .name { flex: 1; min-width: 0; font-size: 16px; font-weight: 500; line-height: 40px; color: var(--secondary-text-color);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .header > svg { flex: none; }
  .info { padding: 0 16px; margin-top: -4px; display: flex; align-items: baseline; gap: 4px; }
  .info .mode { align-self: center; display: flex; margin-right: 4px; }
  .value { font-size: 28px; line-height: 33.6px; color: var(--primary-text-color); }
  .unit { font-size: 16px; color: var(--secondary-text-color); }
  .goal { margin-left: auto; color: var(--secondary-text-color); font-size: 14px; }
  .now-row { display: flex; align-items: center; gap: 10px; padding: 0 16px 4px; flex-wrap: wrap; }
  .big { display: inline-flex; align-items: center; gap: 6px; font-size: 22px; line-height: 32px; color: var(--primary-text-color); }
  .pill { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 8px; border-radius: 11px; font-size: 12px;
    border: 1px solid var(--divider-color); color: var(--primary-text-color); }
  .pill i { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .chip { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 8px 0 6px; border-radius: 12px; font-size: 12px; font-weight: 500;
    background: color-mix(in srgb, var(--chip) 20%, transparent); color: var(--chip); white-space: nowrap; flex: none; }
  .energy { margin-left: auto; display: flex; }
  .graph { display: block; overflow: visible; }
  svg text { fill: var(--secondary-text-color); font: 11px var(--ha-font-family-body, Roboto, Noto, sans-serif); }
  svg text.now { fill: var(--disabled-text-color); font-size: 12px; font-weight: 500; }
  svg text.axis { fill: var(--disabled-text-color); }
  .warn { padding: 0 16px 16px; color: var(--secondary-text-color); }
`;

// ===================================================================================== shared base
class StatusCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._seq = 0;
    this._uid = Math.random().toString(36).slice(2, 8);
  }

  setConfig(config) {
    if (!config || typeof config.entity !== "string" || !config.entity.includes(".")) {
      throw new Error("Choose an AC Optimiser entity (entity: sensor.…)");
    }
    const changed = !this._config || this._config.entity !== config.entity;
    this._config = { ...this.constructor.defaults, ...config };
    if (changed) {
      this._data = null;
      this._lu = null;
      if (this._hass) this._load();
    }
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (!this._config) return;
    // Refetch once per optimiser cycle: when its decision sensor updates.
    const lu = this._data?.decision_entity ? hass.states[this._data.decision_entity]?.last_updated : null;
    if (first || (lu && lu !== this._lu)) {
      this._lu = lu;
      this._load();
    }
    const dark = !!hass.themes?.darkMode;
    if (first || dark !== this._dark || hass.locale !== this._locale) {
      this._dark = dark;
      this._locale = hass.locale;
      this._render();
    }
  }

  getGridOptions() {
    return { columns: 6, min_columns: 4 };
  }

  connectedCallback() {
    const tick = () => {
      if (Date.now() - (this._loadedAt || 0) > 6 * 60000) this._load();
      else this._render(); // "now" moves on
      this._timer = setTimeout(tick, 60000);
    };
    this._timer = setTimeout(tick, 60000);
    this._ro = new ResizeObserver(() => {
      if (this.clientWidth && this.clientWidth !== this._w) this._render();
    });
    this._ro.observe(this);
  }

  disconnectedCallback() {
    clearTimeout(this._timer);
    this._ro?.disconnect();
    this._hideTip();
  }

  async _load() {
    const hass = this._hass, id = this._config?.entity;
    if (!hass || !id) return;
    const seq = ++this._seq;
    try {
      const data = await hass.callWS({ type: "ac_optimiser/timeline", entity_id: id });
      if (seq !== this._seq) return;
      this._data = data;
      this._loadedAt = Date.now();
      this._error = null;
      if (!this._lu && data.decision_entity) this._lu = hass.states[data.decision_entity]?.last_updated;
    } catch (e) {
      if (seq !== this._seq) return;
      this._error = e?.code === "not_found" ? `${id} is not an AC Optimiser entity` : e?.message || String(e);
    }
    this._render();
  }

  // Server time now: the fetch time moved on by the time since.
  _now() {
    return this._data.now + (Date.now() - this._loadedAt) / 1000;
  }

  _card() {
    const root = this.shadowRoot;
    if (!root.querySelector("ha-card")) {
      root.innerHTML = `<style>${CSS}</style><ha-card></ha-card>`;
      const card = root.querySelector("ha-card");
      card.addEventListener("pointermove", (e) => this._tip(e));
      // A finger lifting also fires pointerleave; tapped tips hide on their own timer.
      card.addEventListener("pointerleave", (e) => {
        if (e.pointerType === "mouse") this._hideTip();
      });
      card.addEventListener("pointerup", (e) => {
        if (e.pointerType === "touch" || e.pointerType === "pen") this._tip(e, true);
      });
    }
    const card = root.querySelector("ha-card");
    card.style.cssText = fadeVars(!!this._hass?.themes?.darkMode);
    return card;
  }

  _tip(e, tapped = false) {
    const path = e.composedPath();
    const line = path.find((n) => n.dataset?.pts);
    const tipped = path.find((n) => n.dataset?.tip);
    let text = null;
    if (line) {
      const x = e.clientX - line.ownerSVGElement.getBoundingClientRect().left;
      text = `${line.dataset.line}${deg(valueAt(JSON.parse(line.dataset.pts), x))}`;
    } else if (tipped) text = tipped.dataset.tip;
    const el = tooltip();
    if (!text) return this._hideTip();
    el.textContent = text;
    el.style.left = `${Math.max(4, Math.min(innerWidth - 270, e.clientX + 12))}px`;
    el.style.top = `${e.clientY + 16}px`;
    el.style.opacity = ".95";
    clearTimeout(this._tipTimer);
    if (tapped) this._tipTimer = setTimeout(() => this._hideTip(), 2500);
  }

  _hideTip() {
    const el = document.getElementById("ac-optimiser-tip");
    if (el) el.style.opacity = "0";
  }

  _message(card, header, text) {
    card.innerHTML = `${header}<div class="warn">${esc(text)}</div>`;
  }
}

// ======================================================================================= room card
class RoomCard extends StatusCard {
  static defaults = { hours_back: 6, hours_ahead: 3 };

  static getStubConfig(hass) {
    return { entity: findEntity(hass, "comfort_target") || "", hours_back: 6, hours_ahead: 3 };
  }

  static getConfigForm() {
    return configForm("Any of the room's AC Optimiser entities", 6, 3);
  }

  getCardSize() {
    return 3;
  }

  _render() {
    const hass = this._hass, cfg = this._config;
    if (!hass || !cfg) return;
    const card = this._card();
    const d = this._data;
    const zone = d?.zones?.find((z) => z.id === d.zone);
    const name = cfg.name || zone?.name || "";
    const header = `<div class="header"><div class="name">${esc(name)}</div></div>`;
    if (this._error) return this._message(card, header, this._error);
    if (!d) return this._message(card, header, "Loading…");
    if (!zone) return this._message(card, header, "Choose one of a room's AC Optimiser entities.");
    const W = this.clientWidth;
    this._w = W;
    if (!W) return;
    const unit = hass.config?.unit_system?.temperature || "°C";
    const now = this._now(), a = now - cfg.hours_back * 3600, b = now + cfg.hours_ahead * 3600;
    const X = (t) => ((t - a) / (b - a)) * W;
    const uid = `r${this._uid}`;

    // Control status at a point: from the system point recorded with it. Points rebuilt from the sample log
    // have none, so they show what the heads did.
    const sysAt = new Map(d.system.history.map((p) => [p.t, p.c]));
    const controlAt = (t) => sysAt.get(t) || "off";
    // Segments: runs of points with the same state (from the last point before the window), then the prediction.
    const hist = zone.history;
    const first = Math.max(0, hist.findIndex((p) => p.t > a) - 1);
    const shownHist = hist.findIndex((p) => p.t > a) < 0 ? hist.slice(-1) : hist.slice(first);
    const segs = [];
    const stateKey = (p) => JSON.stringify({ ...p, t: 0, T: 0, g: 0, c: controlAt(p.t) });
    runs(shownHist, stateKey, now).forEach(([s, e, , p]) => {
      if (e > a && p.b) segs.push({ a: Math.max(s, a), b: e, p, c: controlAt(p.t) });
    });
    const pred = zone.prediction || [];
    let prevT = now;
    for (const p of pred) {
      if (prevT >= b) break;
      const g = segs[segs.length - 1];
      if (g?.ahead && g.b === prevT && stateKey({ ...g.p, t: p.t }) === stateKey(p)) g.b = Math.min(p.t, b);
      else if (p.b) segs.push({ a: prevT, b: Math.min(p.t, b), p, c: d.control, ahead: true });
      prevT = p.t;
    }
    const last = hist[hist.length - 1];

    // Scale to the home band (nudged); a widened band is clipped at the graph's edges.
    const temps = hist.filter((p) => p.t >= a && p.T != null).map((p) => p.T)
      .concat(pred.filter((p) => p.T != null).map((p) => p.T), (zone.natural || []).map((p) => p[1]));
    const vals = temps.concat(segs.flatMap(({ p }) => {
      const home = p.h || p.b, n = p.n || 0;
      return [home[0] + n, home[1] + n];
    }));
    let lo = Math.min(...vals) - 0.6, hi = Math.max(...vals) + 0.6;
    if (hi - lo < 3) {
      lo -= (3 - (hi - lo)) / 2;
      hi = lo + 3;
    }
    const TOP = 18, H = 92, Hh = H + 14;
    const Y = (v) => TOP + ((hi - Math.max(lo, Math.min(hi, v))) / (hi - lo)) * (H - TOP);

    let s = `<defs>${grad(`${uid}fc`, COL.cool, true)}${grad(`${uid}fh`, COL.heat, false)}${grad(`${uid}fau`, COL.heat_cool, true)}${grad(`${uid}fad`, COL.heat_cool, false)}
      ${stripes(`${uid}sc`, COL.cool)}${stripes(`${uid}sh`, COL.heat)}${maskGrad(`${uid}gu`, true)}${maskGrad(`${uid}gd`, false)}
      <mask id="${uid}mu" maskContentUnits="objectBoundingBox"><rect width="1" height="1" fill="url(#${uid}gu)"/></mask>
      <mask id="${uid}md" maskContentUnits="objectBoundingBox"><rect width="1" height="1" fill="url(#${uid}gd)"/></mask>
      ${stripes(`${uid}aw`, "rgba(var(--rgb-primary-text-color, 33, 33, 33), .10)")}</defs>`;

    // Band drawing (agreed design):
    //  - Striped: the band was loosened (nobody home, the loose side of a nudge).
    //  - Tinted, with the act's icon: an act tightened an edge (free energy, pre-conditioning, a nudge, arriving soon,
    //    a manual change). The tint shows only while that side's mode runs; the icon stays. A thin dashed line in the
    //    side's colour marks where the edge would have been.
    //  - The edge in force is the 2 px line: strong with its fade while that mode runs, faint otherwise.
    //  - A striped fade: the room wanted heating or cooling that didn't run (waiting, lockout, control off, paused).
    const SIZE = 18, regions = [];
    const addRegion = (key, x, w, cy, ic, c, t) => {
      const r = regions.find((r) => r.key === key && Math.abs(r.x + r.w - x) < 0.5);
      if (r) r.w += w;
      else regions.push({ key, x, w, cy, ic, c, t });
    };
    const P = 6 * Math.SQRT2; // dashes in phase with the 45° stripes, so the two don't moiré
    let prevTop = null, prevBot = null;
    for (const g of segs) {
      const { p, c } = g;
      const x = X(g.a), w = X(g.b) - X(g.a);
      if (w <= 0) continue;
      const mode = shown(p, c), cool = mode === "cool", heat = mode === "heat";
      const B = p.b, home = p.h || p.b, n = p.n || 0, N = [home[0] + n, home[1] + n];
      const area = (v1, v2) => [Y(Math.max(v1, v2)), Math.abs(Y(v1) - Y(v2))];
      const tipAttr = (t) => (t ? ` data-tip="${esc(t)}"` : "");
      const hatch = (v1, v2, t) => {
        if (Math.abs(v1 - v2) < 0.01) return;
        const [y, hh] = area(v1, v2);
        s += `<rect x="${x}" y="${y}" width="${w}" height="${hh}" fill="url(#${uid}aw)"${tipAttr(t)}/>`;
      };
      const dash = (v, col) => {
        const y0 = Y(v), off = (((x + y0) % P) + P) % P;
        s += `<path d="M${x} ${y0}H${x + w}" stroke="${col}" stroke-width="1" stroke-dasharray="${P / 2} ${P / 2}" stroke-dashoffset="${off}" opacity=".8"/>`;
      };
      const tint = (v1, v2, col, ic, t, side, edge, filled = true) => {
        const [y, hh] = area(v1, v2);
        s += `<rect x="${x}" y="${y}" width="${w}" height="${hh}" fill="${col}" fill-opacity="${filled ? 0.18 : 0}"${tipAttr(t)}/>`;
        const fits = hh >= SIZE + 4, cy = fits ? y + hh / 2 : side === "top" ? Y(edge) - 4 - SIZE / 2 : Y(edge) + 4 + SIZE / 2;
        addRegion(`${ic}|${Math.round(cy)}`, x, w, cy, ic, col, t);
      };

      // presence: the widened parts are striped while nobody is home (and while arriving, from the away band)
      if (p.pr === "away") {
        hatch(N[1], B[1], `Away mode: ${deg(B[1])}`);
        hatch(B[0], N[0], `Away mode: ${deg(B[0])}`);
      }
      let top = B[1], bot = B[0];
      if (p.pr === "arriving" && p.aw) {
        const aw = p.aw;
        hatch(B[1], aw[1], null);
        hatch(aw[0], B[0], null);
        const nearTop = p.T != null ? p.T >= (B[0] + B[1]) / 2 : true;
        if (cool || (!heat && nearTop)) tint(B[1], aw[1], COL.cool, MDI.homeImport, `Arriving soon: ${deg(B[1])}`, "top", B[1], cool);
        else tint(aw[0], B[0], COL.heat, MDI.homeImport, `Arriving soon: ${deg(B[0])}`, "bot", B[0], heat);
        dash(aw[1], COL.cool);
        dash(aw[0], COL.heat);
      }
      // a nudge tightens one side (tinted, arrow) and loosens the other (striped)
      if (n < 0) {
        tint(N[1], home[1], COL.cool, MDI.arrowDown, `Nudged cooler: ${deg(N[1])}`, "top", N[1], cool);
        hatch(N[0], home[0], `Nudged cooler: ${deg(N[0])}`);
        dash(home[1], COL.cool);
      } else if (n > 0) {
        tint(home[0], N[0], COL.heat, MDI.arrowUp, `Nudged warmer: ${deg(N[0])}`, "bot", N[0], heat);
        hatch(home[1], N[1], `Nudged warmer: ${deg(N[1])}`);
        dash(home[0], COL.heat);
      }
      // an act moved where heating or cooling starts: free energy or pre-conditioning
      if (p.e) {
        const pre = p.a === "pre", ic = pre ? MDI.clockFast : MDI.lightning;
        if (p.e[1] < top - 0.01) {
          tint(p.e[1], top, COL.cool, ic, `${pre ? "Pre-cooling" : "Free energy"}: ${deg(p.e[1])}`, "top", p.e[1], cool);
          dash(top, COL.cool);
          top = p.e[1];
        }
        if (p.e[0] > bot + 0.01) {
          tint(bot, p.e[0], COL.heat, ic, `${pre ? "Pre-heating" : "Free energy"}: ${deg(p.e[0])}`, "bot", p.e[0], heat);
          dash(bot, COL.heat);
          bot = p.e[0];
        }
      }
      // a manual change (control paused): the head's side moves to its setpoint, the other side is dashed
      let dashTop = false, dashBot = false;
      const manual = c === "paused" && p.hs != null ? p.hs : null;
      if (manual != null) {
        const t = `Manual${mode === "heat_cool" ? ", heat/cool" : ""}: ${deg(manual)}`;
        if (cool) {
          if (manual < top) {
            tint(manual, top, COL.cool, MDI.thermostat, t, "top", manual);
            dash(top, COL.cool);
          } else hatch(top, manual, t);
          top = manual;
          dashBot = true;
        } else if (heat) {
          if (manual > bot) {
            tint(bot, manual, COL.heat, MDI.thermostat, t, "bot", manual);
            dash(bot, COL.heat);
          } else hatch(manual, bot, t);
          bot = manual;
          dashTop = true;
        } else dashTop = dashBot = true;
      }
      // heat/cool (auto): the head holds its own setpoint from both sides
      if (mode === "heat_cool" && p.hs != null) {
        const yA = Y(p.hs), t = `${manual != null ? "Manual, heat/cool" : "Heat/cool"}: ${deg(p.hs)}`;
        s += `<rect x="${x}" y="${yA - FADE}" width="${w}" height="${FADE}" fill="url(#${uid}fau)" pointer-events="none"/><rect x="${x}" y="${yA}" width="${w}" height="${FADE}" fill="url(#${uid}fad)" pointer-events="none"/>`;
        s += `<path d="M${x} ${yA}H${x + w}" stroke="${COL.heat_cool}" stroke-width="2"${tipAttr(t)}/>`;
        if (manual != null) addRegion("auto", x, w, yA - 4 - SIZE / 2, MDI.thermostat, COL.heat_cool, t);
        dashTop = dashBot = true;
      }
      if (mode === "dry") {
        const [y, hh] = area(bot, top);
        s += `<rect x="${x}" y="${y}" width="${w}" height="${hh}" fill="${COL.dry}" fill-opacity=".14" data-tip="Drying"/>`;
        addRegion(`dry|${Math.round(y + hh / 2)}`, x, w, y + hh / 2, MDI.waterPercent, COL.dry, "Drying");
      }
      // fades and the edges in force
      if (cool) s += `<rect x="${x}" y="${Y(top) - FADE}" width="${w}" height="${FADE}" fill="url(#${uid}fc)" pointer-events="none"/>`;
      if (heat) s += `<rect x="${x}" y="${Y(bot)}" width="${w}" height="${FADE}" fill="url(#${uid}fh)" pointer-events="none"/>`;
      const edge = (from, to, col, on, dashed) => {
        const y0 = Y(to), off = (((x + y0) % P) + P) % P;
        s += dashed
          ? `<path d="M${x} ${y0}H${x + w}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="${P / 2} ${P / 2}" stroke-dashoffset="${off}" opacity=".6"/>`
          : `<path d="M${x} ${Y(from)}V${y0}H${x + w}" fill="none" stroke="${col}" stroke-width="2" opacity="${on ? 1 : 0.35}"/>`;
      };
      edge(prevTop ?? top, top, COL.cool, cool, dashTop);
      edge(prevBot ?? bot, bot, COL.heat, heat, dashBot);
      prevTop = top;
      prevBot = bot;
      // wanted but not running: a striped fade on the side it wants
      // (not while paused: the manual change marks say why)
      if (p.d && p.d !== "paused" && (p.w === "cool" || p.w === "heat") && mode !== p.w) {
        const t = (WAIT[p.d] || (() => ""))(p.w);
        s += p.w === "cool"
          ? `<rect x="${x}" y="${Y(top) - FADE}" width="${w}" height="${FADE}" fill="url(#${uid}sc)" mask="url(#${uid}mu)"${tipAttr(t)}/>`
          : `<rect x="${x}" y="${Y(bot)}" width="${w}" height="${FADE}" fill="url(#${uid}sh)" mask="url(#${uid}md)"${tipAttr(t)}/>`;
      }
    }
    for (const r of regions) if (r.w >= 8) s += icon(r.ic, r.x + r.w / 2, r.cy, SIZE, r.c, r.t);

    // Room temperature, with gaps where it was missing.
    const linePts = [];
    let line = "", pen = false, prev = null;
    for (const p of shownHist) {
      if (p.T == null || (prev && p.t - prev > GAP)) pen = false;
      prev = p.t;
      if (p.T == null) continue;
      const t = Math.max(p.t, a);
      line += `${pen ? "L" : "M"}${X(t).toFixed(1)} ${Y(p.T).toFixed(1)}`;
      pen = true;
      linePts.push([t, p.T]);
    }
    const hit = (pts, label) => (pts.length < 2 ? "" :
      `<path d="${pts.map((q, i) => `${i ? "L" : "M"}${X(q[0]).toFixed(1)} ${Y(q[1]).toFixed(1)}`).join("")}" fill="none" stroke="transparent" stroke-width="10" data-line="${esc(label)}" data-pts="${esc(JSON.stringify(pts.map((q) => [+X(q[0]).toFixed(1), q[1]])))}"/>`);
    const path = (pts) => pts.map((q, i) => `${i ? "L" : "M"}${X(q[0]).toFixed(1)} ${Y(q[1]).toFixed(1)}`).join("");
    s += `<path d="${line}" fill="none" stroke="var(--primary-text-color)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    s += hit(linePts, "");
    const lastT = last?.T;
    if (lastT != null) {
      const natural = [[now, lastT], ...(zone.natural || []).filter((q) => q[0] > now && q[0] <= b)];
      if (natural.length > 1) {
        s += `<path d="${path(natural)}" fill="none" stroke="var(--secondary-text-color)" stroke-width="1.5" stroke-dasharray="1 3" stroke-linecap="round"/>`;
        s += hit(natural, "Natural change: ");
      }
      const ahead = [[now, lastT], ...pred.filter((q) => q.T != null && q.t <= b).map((q) => [q.t, q.T])];
      if (ahead.length > 1) {
        s += `<path d="${path(ahead)}" fill="none" stroke="var(--primary-text-color)" stroke-width="2" stroke-dasharray="4 3" opacity=".7"/>`;
        s += hit(ahead, "Prediction: ");
      }
    }
    s += nowMark(X(now), Hh, W).svg;

    // Header: the room's mode now, temperature and band.
    const cNow = controlAt(now), mode = last ? shown(last, cNow) : "off";
    const goalTip = last?.w && last.g != null && (last.w === "cool" || last.w === "heat") && mode === last.w
      ? `${VERB[mode]} to ${deg(last.g)}` : VERB[mode] || "Idle";
    const band = last?.b;
    card.innerHTML = `<div class="header"><div class="name">${esc(name)}</div></div>
      <div class="info"><span class="mode">${htmlIcon(MODE_ICON[mode] || MDI.homeThermometer, MODE_ICON[mode] ? COL[mode] : "var(--state-icon-color)")}</span>
        <span class="value">${last?.T == null ? "–" : last.T.toFixed(1)}</span><span class="unit">${esc(unit)}</span>
        ${band ? `<span class="goal" data-tip="${esc(goalTip)}">${num(band[0])}–${deg(band[1])}</span>` : ""}</div>
      <svg class="graph" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}" style="margin-top:2px;margin-bottom:-1px">${s}</svg>`;
  }
}

// ================================================================================== optimiser card
class OptimiserCard extends StatusCard {
  static defaults = { hours_back: 24, hours_ahead: 6 };

  static getStubConfig(hass) {
    return { entity: findEntity(hass, "decision") || "", hours_back: 24, hours_ahead: 6 };
  }

  static getConfigForm() {
    return configForm("Any AC Optimiser entity", 24, 6);
  }

  getCardSize() {
    return 4;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _render() {
    const hass = this._hass, cfg = this._config;
    if (!hass || !cfg) return;
    const card = this._card();
    const d = this._data;
    const name = cfg.name || "AC Optimiser";
    const control = d?.control;
    const CHIP = {
      active: ["var(--primary-color)", MDI.robot, "Active", "Active control on"],
      off: ["var(--secondary-text-color)", MDI.eye, "Observing", "Active control off"],
      paused: ["var(--state-climate-heat-cool-color, #ffc107)", MDI.pause, "Paused", "Paused after a manual change"],
    }[control];
    const chip = CHIP ? `<span class="chip" style="--chip:${CHIP[0]}" data-tip="${esc(CHIP[3])}">${htmlIcon(CHIP[1], "currentColor", 16)}${esc(CHIP[2])}</span>` : "";
    const header = `<div class="header">${htmlIcon(MDI.robot, "var(--state-icon-color)")}<div class="name">${esc(name)}</div>${chip}</div>`;
    if (this._error) return this._message(card, header, this._error);
    if (!d) return this._message(card, header, "Loading…");
    const W = this.clientWidth;
    this._w = W;
    if (!W) return;
    const fmt = clock(hass);
    const now = this._now(), a = now - cfg.hours_back * 3600, b = now + cfg.hours_ahead * 3600;
    const L = 84, R = 12;
    const X = (t) => L + ((Math.max(a, Math.min(b, t)) - a) / (b - a)) * (W - L - R);
    const uid = `o${this._uid}`;
    const zones = d.zones;
    const names = Object.fromEntries(zones.map((z) => [z.id, z.name]));

    // Per system point: the zones' points at the same time (they are recorded together).
    const byTime = zones.map((z) => new Map(z.history.map((p) => [p.t, p])));
    const sysHist = d.system.history;
    const state = (sp, zps) => {
      const c = sp.c || "off";
      const running = zones.filter((z, i) => zps[i] && RUNNING.includes(shown(zps[i], c)));
      let mode = c === "active" ? sp.m || "off" : running.length ? shown(zps[zones.indexOf(running[0])], c) : "off";
      if (mode !== "off" && !running.length) running.push(...zones.filter((z, i) => zps[i]?.m === mode));
      let type = null;
      if (mode === "off") type = zps.some((p) => p?.ho) ? "hold" : null;
      else if (sp.s && (mode === "cool" || mode === "heat")) type = "free";
      else if (running.some((z) => zps[zones.indexOf(z)]?.a === "pre")) type = "pre";
      else type = mode;
      const who = running.map((z) => z.name);
      let tip = "";
      if (type === "hold") tip = `Holding off: ${join(zones.filter((z, i) => zps[i]?.ho).map((z) => z.name))} will return to the band without AC`;
      else if (type === "free") tip = `${VERB[mode]} ${join(who)} on free energy`;
      else if (type === "pre") tip = `Pre-${VERB[mode].toLowerCase()} ${join(who)}`;
      else if (type) tip = `${VERB[mode] || mode} ${join(who)}`;
      return { type, tip, mode };
    };

    let s = `<defs>${stripes(`${uid}ctl`, "rgba(var(--rgb-primary-text-color, 33, 33, 33), .35)")}</defs>`;
    let y = 4;
    const SYS = 18;
    // AC row: one block per run of the same state, rounded only at the ends of touching runs; the prediction faded.
    s += `<text x="12" y="${y + 13}">AC</text><rect x="${L}" y="${y}" width="${Math.max(0, X(now) - L)}" height="${SYS}" rx="3" fill="${COL.track}"/>`;
    const blocks = [];
    const firstIn = Math.max(0, sysHist.findIndex((p) => p.t > a) - 1);
    const hist = sysHist.slice(firstIn);
    runs(hist, (sp) => {
      const st = state(sp, byTime.map((m) => m.get(sp.t)));
      return st.type ? `${st.type}|${st.tip}` : "";
    }, now).forEach(([s0, e0, k]) => {
      if (k && e0 > a) blocks.push([s0, e0, k.split("|")[0], k.split("|").slice(1).join("|"), false]);
    });
    const sysPred = d.system.prediction || [];
    let prevT = now;
    sysPred.forEach((sp, i) => {
      const st = state(sp, zones.map((z) => (z.prediction || [])[i]));
      if (st.type && prevT < b) {
        const lastB = blocks[blocks.length - 1];
        if (lastB && lastB[4] && lastB[2] === st.type && lastB[1] === prevT) lastB[1] = sp.t;
        else blocks.push([prevT, sp.t, st.type, `Prediction: ${st.tip.charAt(0).toLowerCase()}${st.tip.slice(1)}`, true]);
      }
      prevT = sp.t;
    });
    // Active control off: hatched over the row
    const pxPerS = (W - L - R) / (b - a);
    const ctl = runs(hist, (sp) => sp.c === "off", now).filter((r) => r[2] && r[1] > a).map(([s0, e0]) => [s0, Math.max(e0, s0 + 2 / pxPerS)]);
    s += blockRow([
      ...blocks.map(([ba, bb, type, tip, pred]) =>
        [X(ba), X(ba) + Math.max(2, X(bb) - X(ba)), `fill="${COL[type]}" opacity="${pred ? 0.4 : 1}" data-tip="${esc(tip)}"`, !pred]),
      ...ctl.map(([ca, cb]) => [X(ca), X(cb), `fill="url(#${uid}ctl)" data-tip="Active control off"`, false]),
    ], y, SYS, 3, `${uid}g`);
    for (const [ba, bb, type, tip, pred] of blocks) {
      const ic = AC_ICON[type];
      if (!ic || X(bb) - X(ba) < 17) continue;
      s += `<g opacity="${pred ? 0.6 : 1}">${icon(ic, (X(ba) + X(bb)) / 2, y + SYS / 2, 13, type === "hold" ? "var(--secondary-text-color)" : "#fff", tip)}</g>`;
    }
    y += SYS + 6;

    // One row per room: when it needed heating or cooling (faded when it wasn't served), and schedule changes ahead.
    for (const z of zones) {
      s += `<text x="12" y="${y + 6}">${esc(z.name)}</text>`;
      const zh = z.history.slice(Math.max(0, z.history.findIndex((p) => p.t > a) - 1));
      const controlAt = new Map(sysHist.map((p) => [p.t, p.c]));
      const needs = (w) => `${z.name} needs ${w === "cool" ? "cooling" : w === "heat" ? "heating" : "drying"}`;
      const lane = [];
      runs(zh, (p) => (p.w ? `${p.w}|${shown(p, controlAt.get(p.t) || "off") === p.w ? 1 : 0}` : ""), now).forEach(([s0, e0, k]) => {
        if (!k || e0 <= a) return;
        const [w, served] = k.split("|");
        lane.push([X(s0), X(s0) + Math.max(2, X(e0) - X(s0)), `fill="${COL[w] || COL.cool}" opacity="${served === "1" ? 1 : 0.35}" data-tip="${esc(needs(w))}"`, served === "1"]);
      });
      let pt = now, prevBand = (zh[zh.length - 1]?.h || zh[zh.length - 1]?.b || []).join(), diamonds = "";
      const ahead = [];
      for (const p of z.prediction || []) {
        if (pt >= b) break;
        const last = ahead[ahead.length - 1];
        if (p.w && last && last[2] === p.w && last[1] === pt) last[1] = p.t;
        else if (p.w) ahead.push([pt, p.t, p.w]);
        const band = p.h || p.b;
        if (band && prevBand && band.join() !== prevBand && p.t <= b)
          diamonds += `<path d="M${X(p.t)} ${y - 1}l4 4.5l-4 4.5l-4 -4.5z" fill="var(--secondary-text-color)" data-tip="${esc(`Schedule change: ${num(band[0])}–${deg(band[1])}`)}"/>`;
        if (band) prevBand = band.join();
        pt = p.t;
      }
      for (const [p0, p1, w] of ahead)
        lane.push([X(p0), X(p0) + Math.max(2, X(Math.min(p1, b)) - X(p0)), `fill="${COL[w] || COL.cool}" opacity=".4" data-tip="${esc(`Prediction: ${needs(w)}`)}"`, false]);
      s += blockRow(lane, y + 1, 5, 2.5, `${uid}z${zones.indexOf(z)}_`) + diamonds;
      y += 14;
    }

    // Energy row: free energy (the only energy input that changes a decision) in green; the other states as
    // blocks in the track colour with gaps between them, snapped to the 5-minute cycle. Blocks too narrow to see
    // are folded into the one before; free energy never is.
    y += 2;
    const EH = 8, SPACE = 1.5;
    s += `<text x="12" y="${y + 7}">Energy</text>`;
    const cat = (p) => (p.f ? (p.en === "curtailed" ? "curtailed" : "negative") : p.en || "unknown");
    const slots = [];
    for (let t = Math.ceil(a / 300) * 300, i = 0, cur = null; t < now; t += 300) {
      while (i < sysHist.length && sysHist[i].t <= t) cur = sysHist[i++];
      slots.push({ t, v: cur && t - cur.t < GAP ? cat(cur) : "unknown" });
    }
    const isFree = (v) => v === "curtailed" || v === "negative";
    const merged = [];
    for (const r of runs(slots, (p) => p.v, now)) {
      const prev = merged[merged.length - 1];
      if (prev && !isFree(r[2]) && !isFree(prev[2]) && (X(r[1]) - X(r[0]) < 3 || r[2] === prev[2])) prev[1] = r[1];
      else merged.push([...r]);
    }
    for (const [s0, e0, v] of merged) {
      if (v === "unknown") continue;
      const w = X(e0) - X(s0) - SPACE;
      if (w <= 0) continue;
      const free = isFree(v);
      const tip = free ? (v === "curtailed" ? "Free energy: solar curtailed" : "Free energy: negative feed-in") : ENERGY[v] || v;
      s += `<rect x="${X(s0) + SPACE / 2}" y="${y}" width="${w}" height="${EH}" rx="2" fill="${free ? COL.free : COL.faint}" data-tip="${esc(tip)}"/>`;
    }
    y += EH + 2;

    // Time axis: every 6 hours, hidden where it would overlap "now" or the edge.
    const Hh = y + 14, mark = nowMark(X(now), Hh, W);
    for (let t = Math.ceil(a / 900) * 900; t <= b; t += 900) {
      const m = fmt.minutes(t);
      if (m % 360 !== 0) continue;
      const lx = X(t), label = fmt.label(t), half = label.length * 3.2;
      if ((lx + half + 8 > mark.left && lx - half - 8 < mark.right) || lx + half > W - 4 || lx - half < L - 8) continue;
      s += `<text class="axis" x="${lx}" y="${Hh - 3}" text-anchor="middle">${esc(label)}</text>`;
    }
    s += mark.svg;

    // Now: the system mode, which rooms it is for, and the energy source.
    const lastSys = sysHist[sysHist.length - 1];
    const lastZ = zones.map((z) => z.history[z.history.length - 1]);
    const st = lastSys ? state(lastSys, lastSys ? byTime.map((m) => m.get(lastSys.t)) : []) : { type: null, mode: "off" };
    const word = st.type === "pre" ? `Pre-${VERB[st.mode].toLowerCase()}` : VERB[st.mode] || "Idle";
    const bigIcon = st.type === "pre" ? MDI.clockFast : MODE_ICON[st.mode] || MDI.homeThermometer;
    const bigCol = MODE_ICON[st.mode] ? COL[st.mode] : "var(--state-icon-color)";
    const pills = zones.map((z, i) => {
      const p = lastZ[i];
      if (!p) return "";
      const m = shown(p, lastSys?.c || "off");
      const active = RUNNING.includes(m) && m === st.mode;
      if (!active && !p.w) return "";
      const off = p.T == null || !p.b ? null : p.T > p.b[1] ? `${num(p.T - p.b[1])}° over` : p.T < p.b[0] ? `${num(p.b[0] - p.T)}° under` : null;
      const col = COL[active ? m : p.w] || COL.cool;
      return `<span class="pill"${off ? ` data-tip="${esc(off)}"` : ""}><i style="background:${col};opacity:${active ? 1 : 0.35}"></i>${esc(z.name)}</span>`;
    }).join("");
    const en = lastSys?.f ? [COL.free, MDI.lightning, "Free energy"] : lastSys?.en && ENERGY[lastSys.en]
      ? [ENERGY_COLOUR[lastSys.en] || "var(--secondary-text-color)", MDI.plug, ENERGY[lastSys.en]] : null;
    card.innerHTML = `${header}
      <div class="now-row"><span class="big">${htmlIcon(bigIcon, bigCol, 28)}${esc(word)}</span>${pills}
        ${en ? `<span class="energy" data-tip="${esc(en[2])}">${htmlIcon(en[1], en[0], 18)}</span>` : ""}</div>
      <svg class="graph" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}" style="margin-bottom:-1px">${s}</svg>`;
  }
}

// ============================================================================================ setup
// The first AC Optimiser entity with this translation key (for a new card's default).
function findEntity(hass, key) {
  return Object.values(hass?.entities || {}).find((e) => e.platform === "ac_optimiser" && e.translation_key === key)?.entity_id;
}

function configForm(entityHelp, back, ahead) {
  const LABELS = { entity: "Entity", name: "Name", hours_back: "Hours to show before now", hours_ahead: "Hours to show after now" };
  return {
    schema: [
      { name: "entity", required: true, selector: { entity: { filter: { integration: "ac_optimiser" } } } },
      { name: "name", selector: { text: {} } },
      { type: "grid", name: "", schema: [
        { name: "hours_back", default: back, selector: { number: { min: 1, max: 24, step: 1, mode: "box", unit_of_measurement: "h" } } },
        { name: "hours_ahead", default: ahead, selector: { number: { min: 1, max: 6, step: 1, mode: "box", unit_of_measurement: "h" } } },
      ] },
    ],
    computeLabel: (s) => LABELS[s.name],
    computeHelper: (s) => (s.name === "entity" ? entityHelp : undefined),
  };
}

const suggest = (tag, key) => (hass, entityId) => {
  const e = hass?.entities?.[entityId];
  return e?.platform === "ac_optimiser" && e.translation_key === key ? { config: { type: `custom:${tag}`, entity: entityId } } : null;
};

window.customCards = window.customCards || [];
if (!customElements.get(ROOM_TAG)) {
  customElements.define(ROOM_TAG, RoomCard);
  window.customCards.push({
    type: ROOM_TAG,
    name: "AC Optimiser room",
    description: "A room's temperature, its band, what the optimiser did there and why, and what it expects next.",
    preview: true,
    documentationURL: "https://github.com/othrayte/ha-ac-optimiser#room-card",
    getEntitySuggestion: suggest(ROOM_TAG, "comfort_target"),
  });
}
if (!customElements.get(OPT_TAG)) {
  customElements.define(OPT_TAG, OptimiserCard);
  window.customCards.push({
    type: OPT_TAG,
    name: "AC Optimiser",
    description: "What the optimiser chose for the whole system, which rooms needed it, free energy, and what it plans next.",
    preview: true,
    documentationURL: "https://github.com/othrayte/ha-ac-optimiser#optimiser-card",
    getEntitySuggestion: suggest(OPT_TAG, "decision"),
  });
}
