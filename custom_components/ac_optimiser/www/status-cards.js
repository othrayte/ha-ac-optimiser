// AC Optimiser: the optimiser card, the room card and the targets card.
//
// The optimiser and room cards draw the optimiser's timeline (what it decided, what the heads did and why) for the
// last hours and its prediction for the next few, from `ac_optimiser/timeline`. Meaning is carried by colour, icons
// and chart marks; the words are in tooltips (hover, or tap on a touch screen). A tap or click opens a larger view
// with clock times, controls and older times to scroll back to (`ac_optimiser/history`). No build step and no
// dependencies; colours come from the active HA theme.
//
//   type: custom:ac-optimiser-room-card
//   entity: sensor.living_room_comfort_target   # any of a room's AC Optimiser entities
//   name: Living Room                            # default: the room's name
//   hours_back: 6
//   hours_ahead: 3
//   show_controls: false                         # cooler / warmer nudges around the band
//   show_natural: true                           # the natural change line after "now"
//
//   type: custom:ac-optimiser-card
//   entity: sensor.ac_optimiser_decision         # any AC Optimiser entity
//   name: AC Optimiser
//   hours_back: 24
//   hours_ahead: 6
//
//   type: custom:ac-optimiser-targets-card
//   entity: sensor.living_room_comfort_target   # the room's comfort target
//   name: Living Room
//
// Timeline point keys are documented in core/timeline.py.

const ROOM_TAG = "ac-optimiser-room-card";
const OPT_TAG = "ac-optimiser-card";

const MDI = {
  snowflake: "M20.79,13.95L18.46,14.57L16.46,13.44V10.56L18.46,9.43L20.79,10.05L21.31,8.12L19.54,7.65L20,5.88L18.07,5.36L17.45,7.69L15.45,8.82L13,7.38V5.12L14.71,3.41L13.29,2L12,3.29L10.71,2L9.29,3.41L11,5.12V7.38L8.5,8.82L6.5,7.69L5.92,5.36L4,5.88L4.47,7.65L2.7,8.12L3.22,10.05L5.55,9.43L7.55,10.56V13.45L5.55,14.58L3.22,13.96L2.7,15.89L4.47,16.36L4,18.12L5.93,18.64L6.55,16.31L8.55,15.18L11,16.62V18.88L9.29,20.59L10.71,22L12,20.71L13.29,22L14.7,20.59L13,18.88V16.62L15.5,15.17L17.5,16.3L18.12,18.63L20,18.12L19.53,16.35L21.3,15.88L20.79,13.95M9.5,10.56L12,9.11L14.5,10.56V13.44L12,14.89L9.5,13.44V10.56Z",
  fire: "M17.66 11.2C17.43 10.9 17.15 10.64 16.89 10.38C16.22 9.78 15.46 9.35 14.82 8.72C13.33 7.26 13 4.85 13.95 3C13 3.23 12.17 3.75 11.46 4.32C8.87 6.4 7.85 10.07 9.07 13.22C9.11 13.32 9.15 13.42 9.15 13.55C9.15 13.77 9 13.97 8.8 14.05C8.57 14.15 8.33 14.09 8.14 13.93C8.08 13.88 8.04 13.83 8 13.76C6.87 12.33 6.69 10.28 7.45 8.64C5.78 10 4.87 12.3 5 14.47C5.06 14.97 5.12 15.47 5.29 15.97C5.43 16.57 5.7 17.17 6 17.7C7.08 19.43 8.95 20.67 10.96 20.92C13.1 21.19 15.39 20.8 17.03 19.32C18.86 17.66 19.5 15 18.56 12.72L18.43 12.46C18.22 12 17.66 11.2 17.66 11.2M14.5 17.5C14.22 17.74 13.76 18 13.4 18.1C12.28 18.5 11.16 17.94 10.5 17.28C11.69 17 12.4 16.12 12.61 15.23C12.78 14.43 12.46 13.77 12.33 13C12.21 12.26 12.23 11.63 12.5 10.94C12.69 11.32 12.89 11.7 13.13 12C13.9 13 15.11 13.44 15.37 14.8C15.41 14.94 15.43 15.08 15.43 15.23C15.46 16.05 15.1 16.95 14.5 17.5H14.5Z",
  waterPercent: "M12,3.25C12,3.25 6,10 6,14C6,17.32 8.69,20 12,20A6,6 0 0,0 18,14C18,10 12,3.25 12,3.25M14.47,9.97L15.53,11.03L9.53,17.03L8.47,15.97M9.75,10A1.25,1.25 0 0,1 11,11.25A1.25,1.25 0 0,1 9.75,12.5A1.25,1.25 0 0,1 8.5,11.25A1.25,1.25 0 0,1 9.75,10M14.25,14.5A1.25,1.25 0 0,1 15.5,15.75A1.25,1.25 0 0,1 14.25,17A1.25,1.25 0 0,1 13,15.75A1.25,1.25 0 0,1 14.25,14.5Z",
  lightning: "M11 15H6L13 1V9H18L11 23V15Z",
  currencyUsd: "M7,15H9C9,16.08 10.37,17 12,17C13.63,17 15,16.08 15,15C15,13.9 13.96,13.5 11.76,12.97C9.64,12.44 7,11.78 7,9C7,7.21 8.47,5.69 10.5,5.18V3H13.5V5.18C15.53,5.69 17,7.21 17,9H15C15,7.92 13.63,7 12,7C10.37,7 9,7.92 9,9C9,10.1 10.04,10.5 12.24,11.03C14.36,11.56 17,12.22 17,15C17,16.79 15.53,18.31 13.5,18.82V21H10.5V18.82C8.47,18.31 7,16.79 7,15Z",
  timerSand: "M6,2V8H6V8L10,12L6,16V16H6V22H18V16H18V16L14,12L18,8V8H18V2H6M16,16.5V20H8V16.5L12,12.5L16,16.5M12,11.5L8,7.5V4H16V7.5L12,11.5Z",
  clockFast: "M15,4A8,8 0 0,1 23,12A8,8 0 0,1 15,20A8,8 0 0,1 7,12A8,8 0 0,1 15,4M15,6A6,6 0 0,0 9,12A6,6 0 0,0 15,18A6,6 0 0,0 21,12A6,6 0 0,0 15,6M14,8H15.5V11.78L17.83,14.11L16.77,15.17L14,12.4V8M2,18A1,1 0 0,1 1,17A1,1 0 0,1 2,16H5.83C6.14,16.71 6.54,17.38 7,18H2M3,13A1,1 0 0,1 2,12A1,1 0 0,1 3,11H5.05L5,12L5.05,13H3M4,8A1,1 0 0,1 3,7A1,1 0 0,1 4,6H7C6.54,6.62 6.14,7.29 5.83,8H4Z",
  eye: "M12,9A3,3 0 0,1 15,12A3,3 0 0,1 12,15A3,3 0 0,1 9,12A3,3 0 0,1 12,9M12,4.5C17,4.5 21.27,7.61 23,12C21.27,16.39 17,19.5 12,19.5C7,19.5 2.73,16.39 1,12C2.73,7.61 7,4.5 12,4.5M3.18,12C4.83,15.36 8.24,17.5 12,17.5C15.76,17.5 19.17,15.36 20.82,12C19.17,8.64 15.76,6.5 12,6.5C8.24,6.5 4.83,8.64 3.18,12Z",
  arrowUp: "M15,20H9V12H4.16L12,4.16L19.84,12H15V20Z",
  arrowDown: "M9,4H15V12H19.84L12,19.84L4.16,12H9V4Z",
  robot: "M17.5 15.5C17.5 16.61 16.61 17.5 15.5 17.5S13.5 16.61 13.5 15.5 14.4 13.5 15.5 13.5 17.5 14.4 17.5 15.5M8.5 13.5C7.4 13.5 6.5 14.4 6.5 15.5S7.4 17.5 8.5 17.5 10.5 16.61 10.5 15.5 9.61 13.5 8.5 13.5M23 15V18C23 18.55 22.55 19 22 19H21V20C21 21.11 20.11 22 19 22H5C3.9 22 3 21.11 3 20V19H2C1.45 19 1 18.55 1 18V15C1 14.45 1.45 14 2 14H3C3 10.13 6.13 7 10 7H11V5.73C10.4 5.39 10 4.74 10 4C10 2.9 10.9 2 12 2S14 2.9 14 4C14 4.74 13.6 5.39 13 5.73V7H14C17.87 7 21 10.13 21 14H22C22.55 14 23 14.45 23 15M21 16H19V14C19 11.24 16.76 9 14 9H10C7.24 9 5 11.24 5 14V16H3V17H5V20H19V17H21V16Z",
  pause: "M14,19H18V5H14M6,19H10V5H6V19Z",
  homeThermometer: "M19 8C20.11 8 21 8.9 21 10V16.76C21.61 17.31 22 18.11 22 19C22 20.66 20.66 22 19 22C17.34 22 16 20.66 16 19C16 18.11 16.39 17.31 17 16.76V10C17 8.9 17.9 8 19 8M19 9C18.45 9 18 9.45 18 10V11H20V10C20 9.45 19.55 9 19 9M12 5.69L7 10.19V18H14.1L14 19L14.1 20H5V12H2L12 3L16.4 6.96C15.89 7.4 15.5 7.97 15.25 8.61L12 5.69Z",
  fan: "M12,11A1,1 0 0,0 11,12A1,1 0 0,0 12,13A1,1 0 0,0 13,12A1,1 0 0,0 12,11M12.5,2C17,2 17.11,5.57 14.75,6.75C13.76,7.24 13.32,8.29 13.13,9.22C13.61,9.42 14.03,9.73 14.35,10.13C18.05,8.13 22.03,8.92 22.03,12.5C22.03,17 18.46,17.1 17.28,14.73C16.78,13.74 15.72,13.3 14.79,13.11C14.59,13.59 14.28,14 13.88,14.34C15.87,18.03 15.08,22 11.5,22C7,22 6.91,18.42 9.27,17.24C10.25,16.75 10.69,15.71 10.89,14.79C10.4,14.59 9.97,14.27 9.65,13.87C5.96,15.85 2,15.07 2,11.5C2,7 5.56,6.89 6.74,9.26C7.24,10.25 8.29,10.68 9.22,10.87C9.41,10.39 9.73,9.97 10.14,9.65C8.15,5.96 8.94,2 12.5,2Z",
  // energy icons, as on the user's energy dashboard tiles (mdi:flash, transmission-tower, battery-plus/minus)
  flash: "M7,2V13H10V22L17,10H13L17,2H7Z",
  transmissionTower: "M8.28,5.45L6.5,4.55L7.76,2H16.23L17.5,4.55L15.72,5.44L15,4H9L8.28,5.45M18.62,8H14.09L13.3,5H10.7L9.91,8H5.38L4.1,10.55L5.89,11.44L6.62,10H17.38L18.1,11.45L19.89,10.56L18.62,8M17.77,22H15.7L15.46,21.1L12,15.9L8.53,21.1L8.3,22H6.23L9.12,11H11.19L10.83,12.35L12,14.1L13.16,12.35L12.81,11H14.88L17.77,22M11.4,15L10.5,13.65L9.32,18.13L11.4,15M14.68,18.12L13.5,13.64L12.6,15L14.68,18.12Z",
  batteryPlus: "M13.54 22H7.33C6.6 22 6 21.4 6 20.67V5.33C6 4.6 6.6 4 7.33 4H9V2H15V4H16.67C17.4 4 18 4.6 18 5.33V12C14.69 12 12 14.69 12 18C12 19.54 12.58 20.94 13.54 22M22 17V19H19V22H17V19H14V17H17V14H19V17H22Z",
  batteryMinus: "M13.54 22H7.33C6.6 22 6 21.4 6 20.67V5.33C6 4.6 6.6 4 7.33 4H9V2H15V4H16.67C17.4 4 18 4.6 18 5.33V12C14.69 12 12 14.69 12 18C12 19.54 12.58 20.94 13.54 22M22 17V19H14V17H22Z",
  home: "M10,20V14H14V20H19V12H22L12,3L2,12H5V20H10Z",
  homeImport: "M15 13L11 17V14H2V12H11V9L15 13M5 20V16H7V18H17V10.19L12 5.69L7.21 10H4.22L12 3L22 12H19V20H5Z",
  thermostat: "M16.95,16.95L14.83,14.83C15.55,14.1 16,13.1 16,12C16,11.26 15.79,10.57 15.43,10L17.6,7.81C18.5,9 19,10.43 19,12C19,13.93 18.22,15.68 16.95,16.95M12,5C13.57,5 15,5.5 16.19,6.4L14,8.56C13.43,8.21 12.74,8 12,8A4,4 0 0,0 8,12C8,13.1 8.45,14.1 9.17,14.83L7.05,16.95C5.78,15.68 5,13.93 5,12A7,7 0 0,1 12,5M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12C22,6.47 17.5,2 12,2Z",
  sunSnowflake: "M12.92 1.58L11.18 2.58L12.39 4.67L11.8 6.85L9 7.6L7.38 6L7.42 3.59L5.43 3.59L5.43 5.42L3.59 5.42L3.6 7.42L6 7.42L7.65 9.03L6.9 11.82L4.68 12.4L2.59 11.2L1.59 12.93L3.17 13.84L2.26 15.42L4 16.42L5.19 14.33L7.42 13.75L7.92 14.26L9.32 12.86L8.78 12.32L9.53 9.54L12.32 8.78L12.85 9.32L14.26 7.91L13.73 7.37L14.32 5.19L16.41 4L15.41 2.25L13.83 3.16L12.92 1.58M20.72 4L4 20.72L5.27 22L10.16 17.11C10.63 17.43 11.15 17.68 11.71 17.83C14.38 18.55 17.12 16.96 17.83 14.29C18.22 12.86 17.93 11.36 17.11 10.16L22 5.27L20.72 4M18.74 9C19.18 9.63 19.53 10.38 19.75 11.19C19.97 12 20.03 12.81 19.96 13.61L22.65 10.41L18.74 9M19.32 15.95C19 16.67 18.5 17.35 17.93 17.94C17.34 18.53 16.66 19 15.96 19.34L20.05 20.06L19.32 15.95M9 18.71L10.41 22.66L13.59 19.95C12.81 20 12 19.97 11.19 19.76C10.36 19.54 9.62 19.17 9 18.71Z",
  minus: "M19,13H5V11H19V13Z",
  plus: "M19,13H13V19H11V13H5V11H11V5H13V11H19V13Z",
  plusMinus: "M11,4V9H6V11H11V16H13V11H18V9H13V4H11M6,18V20H18V18H6Z",
  restore: "M13,3A9,9 0 0,0 4,12H1L4.89,15.89L4.96,16.03L9,12H6A7,7 0 0,1 13,5A7,7 0 0,1 20,12A7,7 0 0,1 13,19C11.07,19 9.32,18.21 8.06,16.94L6.64,18.36C8.27,20 10.5,21 13,21A9,9 0 0,0 22,12A9,9 0 0,0 13,3Z",
  play: "M8,5.14V19.14L19,12.14L8,5.14Z",
  close: "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z",
  cog: "M12,8A4,4 0 0,1 16,12A4,4 0 0,1 12,16A4,4 0 0,1 8,12A4,4 0 0,1 12,8M12,10A2,2 0 0,0 10,12A2,2 0 0,0 12,14A2,2 0 0,0 14,12A2,2 0 0,0 12,10M10,22C9.75,22 9.54,21.82 9.5,21.58L9.13,18.93C8.5,18.68 7.96,18.34 7.44,17.94L4.95,18.95C4.73,19.03 4.46,18.95 4.34,18.73L2.34,15.27C2.21,15.05 2.27,14.78 2.46,14.63L4.57,12.97L4.5,12L4.57,11L2.46,9.37C2.27,9.22 2.21,8.95 2.34,8.73L4.34,5.27C4.46,5.05 4.73,4.96 4.95,5.05L7.44,6.05C7.96,5.66 8.5,5.32 9.13,5.07L9.5,2.42C9.54,2.18 9.75,2 10,2H14C14.25,2 14.46,2.18 14.5,2.42L14.87,5.07C15.5,5.32 16.04,5.66 16.56,6.05L19.05,5.05C19.27,4.96 19.54,5.05 19.66,5.27L21.66,8.73C21.79,8.95 21.73,9.22 21.54,9.37L19.43,11L19.5,12L19.43,13L21.54,14.63C21.73,14.78 21.79,15.05 21.66,15.27L19.66,18.73C19.54,18.95 19.27,19.04 19.05,18.95L16.56,17.95C16.04,18.34 15.5,18.68 14.87,18.93L14.5,21.58C14.46,21.82 14.25,22 14,22H10M11.25,4L10.88,6.61C9.68,6.86 8.62,7.5 7.85,8.39L5.44,7.35L4.69,8.65L6.8,10.2C6.4,11.37 6.4,12.64 6.8,13.8L4.68,15.36L5.43,16.66L7.86,15.62C8.63,16.5 9.68,17.14 10.87,17.38L11.24,20H12.76L13.13,17.39C14.32,17.14 15.37,16.5 16.14,15.62L18.57,16.66L19.32,15.36L17.2,13.81C17.6,12.64 17.6,11.37 17.2,10.2L19.31,8.65L18.56,7.35L16.15,8.39C15.38,7.5 14.32,6.86 13.12,6.62L12.75,4H11.25Z",
  arrowExpand: "M10,21V19H6.41L10.91,14.5L9.5,13.09L5,17.59V14H3V21H10M14.5,10.91L19,6.41V10H21V3H14V5H17.59L13.09,9.5L14.5,10.91Z",
  arrowCollapse: "M19.5,3.09L15,7.59V4H13V11H20V9H16.41L20.91,4.5L19.5,3.09M4,13V15H7.59L3.09,19.5L4.5,20.91L9,16.41V20H11V13H4Z",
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
  surplus: "var(--state-icon-color, #44739e)",
  pre: "var(--deep-purple-color, #6e41ab)",
  price: "var(--teal-color, #009688)",
  hold: "rgba(var(--rgb-primary-text-color, 33, 33, 33), .14)",
  track: "rgba(var(--rgb-primary-text-color, 33, 33, 33), .06)",
  faint: "rgba(var(--rgb-primary-text-color, 33, 33, 33), .08)",
};
const MODE_ICON = { cool: MDI.snowflake, heat: MDI.fire, dry: MDI.waterPercent, heat_cool: MDI.sunSnowflake, fan_only: MDI.fan };
const VERB = { cool: "Cooling", heat: "Heating", dry: "Drying", heat_cool: "Heat/cool", fan_only: "Fan" };
const VERBING = { cool: "cooling", heat: "heating", dry: "drying" };
const RUNNING = ["cool", "heat", "dry", "heat_cool", "fan_only"];
const AC_ICON = { dry: MDI.waterPercent, fan_only: MDI.fan, free: MDI.lightning, pre: MDI.clockFast, price: MDI.currencyUsd, hold: MDI.timerSand };
const WAIT = { waiting: (w) => `Waiting to ${w}`, lockout: () => "Lockout", control_off: () => "Active control off", paused: () => "Paused after a manual change" };
const ENERGY = {
  curtailed: "Free energy: solar curtailed", exporting: "Exporting solar", importing: "Grid import",
  battery_charging: "Battery charging", battery_discharging: "Battery supplying the house", balanced: "Balanced",
};
// Header icon for each energy state, as on the energy dashboard. Green when free, blue while surplus is exported
// or stored, grey otherwise.
const ENERGY_BLUE = new Set(["exporting", "battery_charging"]);
const ENERGY_ICON = {
  curtailed: MDI.flash, exporting: MDI.flash, importing: MDI.transmissionTower,
  battery_charging: MDI.batteryPlus, battery_discharging: MDI.batteryMinus, balanced: MDI.home,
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
  let day;
  try {
    day = new Intl.DateTimeFormat(lang, { weekday: "short", timeZone: hass?.config?.time_zone });
  } catch (e) {
    day = new Intl.DateTimeFormat(lang, { weekday: "short" });
  }
  return {
    label: (t) => fmt.format(new Date(t * 1000)),
    day: (t) => day.format(new Date(t * 1000)),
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
// Blocks within `join` px of each other share one outline: rounded at its ends, square between.
function blockRow(blocks, y, h, rx, id, join = 1) {
  const groups = [];
  for (const [x0, x1] of [...blocks].sort((p, q) => p[0] - q[0])) {
    const g = groups[groups.length - 1];
    if (g && x0 <= g[1] + join) g[1] = Math.max(g[1], x1);
    else groups.push([x0, x1]);
  }
  return groups.map(([g0, g1], i) => {
    let s = `<clipPath id="${id}${i}"><rect x="${g0}" y="${y}" width="${g1 - g0}" height="${h}" rx="${rx}"/></clipPath><g clip-path="url(#${id}${i})">`;
    for (const [x0, x1, attrs, solid] of blocks) if (x0 < g1 && x1 > g0)
      s += `<rect x="${x0}" y="${y}" width="${x1 - x0 + (solid ? 0.5 : 0)}" height="${h}" ${attrs}/>`;
    return `${s}</g>`;
  }).join("");
}

// Widen [lo, hi] to at least `span`, centred on `target` where the data allows: the data always stays in view.
function fitSpan(lo, hi, span, target) {
  if (hi - lo >= span) return [lo, hi];
  const mid = target == null || !isFinite(target) ? (lo + hi) / 2 : target;
  const start = Math.min(lo, Math.max(hi - span, mid - span / 2));
  return [start, start + span];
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

// Clock times along the bottom (the dialog only): every 1, 2, 3, 6 or 12 hours, whichever keeps them about 70 px
// apart; midnight shows the day. Hidden where they would overlap "now" or run off an end.
function timeAxis({ a, b, X, y, W, fmt, mark }) {
  const pxH = X(a + 3600) - X(a);
  const step = [1, 2, 3, 6, 12, 24].find((h) => h * pxH >= 70) || 24;
  let s = "";
  for (let t = Math.ceil(a / 900) * 900; t <= b; t += 900) {
    const m = fmt.minutes(t);
    if (m % (step * 60) !== 0) continue;
    const lx = X(t), label = m === 0 ? fmt.day(t) : fmt.label(t), half = label.length * 3.2;
    if ((lx + half + 8 > mark.left && lx - half - 8 < mark.right) || lx + half > W - 2 || lx - half < 2) continue;
    s += `<text class="axis${m === 0 ? " day" : ""}" x="${lx}" y="${y}" text-anchor="middle">${esc(label)}</text>`;
  }
  return s;
}

// One tooltip per layer: on document.body for the cards (so no card's overflow or transform clips it), and inside
// the dialog while it is open (a modal dialog sits in the top layer, above anything on the page).
function tooltip(root = document.body) {
  let el = root.querySelector(":scope > .ac-optimiser-tip");
  if (!el) {
    el = document.createElement("div");
    el.className = "ac-optimiser-tip";
    el.setAttribute("role", "tooltip");
    el.style.cssText = "position:fixed;z-index:9999;max-width:260px;padding:6px 10px;border-radius:4px;background:#616161;color:#fff;"
      + "font:12px/16px var(--ha-font-family-body, Roboto, Noto, sans-serif);pointer-events:none;opacity:0;transition:opacity .1s;";
    root.appendChild(el);
  }
  return el;
}
function hideTip(root = document.body) {
  const el = root.querySelector(":scope > .ac-optimiser-tip");
  if (el) el.style.opacity = "0";
}
// Show the tooltip for whatever is under the pointer: a line's value at that point, or a mark's data-tip.
function showTip(e, root = document.body, tapped = false, owner = null) {
  const path = e.composedPath();
  const line = path.find((n) => n.dataset?.pts);
  const tipped = path.find((n) => n.dataset?.tip);
  let text = null;
  if (line) {
    const x = e.clientX - line.ownerSVGElement.getBoundingClientRect().left;
    text = `${line.dataset.line}${deg(valueAt(JSON.parse(line.dataset.pts), x))}`;
  } else if (tipped) text = tipped.dataset.tip;
  if (!text) return hideTip(root);
  const el = tooltip(root);
  el.textContent = text;
  el.style.left = `${Math.max(4, Math.min(innerWidth - 270, e.clientX + 12))}px`;
  el.style.top = `${e.clientY + 16}px`;
  el.style.opacity = ".95";
  if (owner) {
    clearTimeout(owner._tipTimer);
    if (tapped) owner._tipTimer = setTimeout(() => hideTip(root), 2500);
  }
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
  ha-card { position: relative; overflow: hidden; height: 100%; display: flex; flex-direction: column; cursor: pointer; }
  .header { display: flex; align-items: center; gap: 8px; padding: 8px 16px 0; }
  .name { flex: 1; min-width: 0; font-size: 16px; font-weight: 500; line-height: 40px; color: var(--secondary-text-color);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .header > svg { flex: none; }
  .info { padding: 0 16px; margin-top: -4px; display: flex; align-items: baseline; gap: 4px; }
  .info .mode { align-self: center; display: flex; margin-right: 4px; }
  /* the icon centres on the temperature, not on the row, which the stacked controls can make taller */
  .temp { display: flex; align-items: baseline; gap: 4px; flex: none; }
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
  svg text.axis.day { fill: var(--secondary-text-color); font-weight: 500; }
  svg text.val { fill: var(--secondary-text-color); font-size: 12px; }
  svg text.in { font-size: 11px; font-weight: 500; pointer-events: none; }
  svg text.row { fill: var(--secondary-text-color); font-size: 13px; }
  .warn { padding: 0 16px 16px; color: var(--secondary-text-color); }
  /* controls, as HA's tile features: 42 px high, 12 px corners, 12 px apart, groups on --disabled-color at 20% */
  .controls { display: flex; gap: 12px; padding: 0 12px 12px; }
  .graph + .controls { padding-top: 8px; }
  .numbtns { flex: 1 1 auto; min-width: 0; display: flex; align-items: center; }
  .nb, .cb { border: 0; background: none; color: var(--primary-text-color); border-radius: 12px; cursor: pointer; display: grid; place-items: center;
    padding: 0; height: 42px; font: 500 14px var(--ha-font-family-body, Roboto, Noto, sans-serif); }
  .nb { width: 35px; flex: none; }
  .cb { flex: none; min-width: 42px; }
  .cb.text { display: flex; gap: 8px; padding: 0 14px 0 10px; }
  .nb:hover:not(:disabled), .cb:hover:not(:disabled) { background: color-mix(in srgb, var(--primary-text-color) 8%, transparent); }
  .cb:disabled { color: var(--disabled-text-color); cursor: default; }
  .group, .cb.group { background: color-mix(in srgb, var(--disabled-color, #bdbdbd) 20%, transparent); border-radius: 12px; height: 42px; }
  .cb.group:hover:not(:disabled) { background: color-mix(in srgb, var(--disabled-color, #bdbdbd) 20%, color-mix(in srgb, var(--primary-text-color) 8%, transparent)); }
  .nbv { flex: 1; min-width: 0; text-align: center; font-weight: 500; font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nbv { display: flex; align-items: center; justify-content: center; }
  .band { white-space: nowrap; }
  /* the band: a button while nudged (tap to go back to the schedule), with a fixed width so − and + stay put */
  .band { box-sizing: border-box; flex: none; border: 0; padding: 0 8px; background: none; font: inherit; color: inherit; white-space: nowrap;
    font-variant-numeric: tabular-nums; display: grid; place-items: center; border-radius: 10px; }
  button.band { cursor: pointer; }
  button.band:hover { background: color-mix(in srgb, currentColor 12%, transparent); }
  button.band:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .band > span { display: inline-flex; align-items: center; }
  .band { align-content: center; }
  .band > .left { font-size: 11px; line-height: 12px; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
  .arrows { width: .62em; height: 1em; margin-left: .3em; flex: none; }
  .arrows.pm { opacity: .7; }
  .fctl { margin-left: auto; display: inline-flex; align-items: center; align-self: center; gap: 0; }
  .fctl .goal { height: 36px; min-width: 64px; margin: 0; }
  .cctl { margin-left: auto; align-self: center; margin-right: -6px; display: flex; align-items: center; flex: none; }
  .crange { font-size: 14px; line-height: 16px; height: 36px; padding: 0 8px; color: var(--secondary-text-color); }
  .cctl.wide .crange { width: 96px; }
  /* the Nudge popup (compact form): in the top layer, so the card's overflow doesn't clip it */
  .npop { inset: auto; margin: 0; padding: 4px 6px; border: 1px solid var(--divider-color); border-radius: 12px; color: var(--primary-text-color);
    background: var(--card-background-color, #fff); box-shadow: 0 4px 12px rgba(0, 0, 0, .25); overflow: visible; }
  .npop .cctl { margin: 0; }
  .dband { height: 34px; min-width: 120px; }
  .crow { display: flex; align-items: center; }
  .fb.small { width: 32px; height: 32px; }
  .fb { position: relative; width: 36px; height: 36px; flex: none; border: 0; padding: 0; background: none; cursor: pointer; display: grid; place-items: center;
    color: var(--secondary-text-color); border-radius: 50%; }
  .fb::before { content: ""; position: absolute; inset: 2px; border-radius: 50%; background: currentColor; opacity: 0; transition: opacity .15s; }
  .fb:hover::before { opacity: .12; }
  .fb:active::before { opacity: .2; }
  .fb:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .fb svg { position: relative; }
  /* HA's control switch: the track at 20% of the colour, the knob half the width */
  .sw { flex: 1 1 auto; height: 42px; border: 0; border-radius: 12px; padding: 0; position: relative; cursor: pointer;
    background: color-mix(in srgb, var(--sw) 20%, transparent); }
  .sw .knob { position: absolute; top: 0; bottom: 0; left: 0; width: 50%; border-radius: 12px; background: var(--sw); color: #fff;
    display: grid; place-items: center; transition: left .18s; }
  .sw[aria-checked="true"] .knob { left: 50%; }
`;

// Older times, from the hourly statistics (before the recorder's full detail): each hour's mean temperature with its
// range as a ribbon, and the edges in force. An edge is level where it held all hour. Where it changed once, from the
// hour before's level to the hour after's, the hour's mean says when, so the step lands then; any other change in an
// hour is a slope across it. Each edge is strong, with its fade, for the share of the hour its mode ran; drying tints
// the band by its share. h: { t, T: [min, mean, max], lo, hi (likewise), heat, cool, dry (0..1) }.
function hourlyLayer({ hours, X, Y, until, uid }) {
  if (!hours.length) return "";
  const H1 = 3600, share = (h, k) => Math.min(1, h?.[k] || 0);
  const byHour = new Map(hours.map((h) => [h.t, h]));
  const at = (t) => byHour.get(Math.floor(t / H1) * H1);
  const near = (q, z) => q != null && Math.abs(q - z) < 0.05;
  const edgePts = (k) => { // runs of points, broken where an hour has no edge
    const segs = [];
    let pts = [];
    const lvl = (h) => {
      if (!h?.[k]) return null;
      const [mn, mean, mx] = h[k], span = mx - mn;
      if (span < 0.05) return mean;
      if (mean - mn <= 0.035 * span) return mn; // all but a couple of minutes: a blip the hour can't place
      if (mx - mean <= 0.035 * span) return mx;
      return null;
    };
    hours.forEach((h, i) => {
      if (!h[k] || hours[i - 1]?.t !== h.t - H1) {
        if (pts.length) segs.push(pts);
        pts = [];
      }
      if (!h[k]) return;
      const x0 = X(h.t), x1 = X(h.t + H1), [mn, mean, mx] = h[k], L = lvl(h);
      if (L != null) return void pts.push([x0, L], [x1, L]);
      const p = pts.length ? pts[pts.length - 1][1] : null;
      const nx = hours[i + 1]?.t === h.t + H1 ? lvl(hours[i + 1]) : null;
      const other = (q) => (near(q, mn) ? mx : near(q, mx) ? mn : null);
      const to = p != null ? other(p) : null;
      if (to != null && near(nx, to)) {
        const tc = Math.min(x1, Math.max(x0, x0 + ((mean - to) / (p - to)) * (x1 - x0)));
        pts.push([x0, p], [tc, p], [tc, to], [x1, to]);
      } else pts.push([x0, p ?? mean], [x1, nx ?? mean]);
    });
    if (pts.length) segs.push(pts);
    return segs;
  };
  const tOf = (x) => hours[0].t + ((x - X(hours[0].t)) / (X(hours[0].t + H1) - X(hours[0].t))) * H1;
  let s = "";
  const hiPts = edgePts("hi"), loPts = edgePts("lo");
  const valueAt = (segs, x) => {
    for (const pts of segs)
      for (let j = pts.length - 1; j > 0; j--) {
        const [x0, v0] = pts[j - 1], [x1, v1] = pts[j];
        if (x >= x0 && x <= x1 && x1 > x0) return v0 + ((x - x0) / (x1 - x0)) * (v1 - v0);
      }
    return null;
  };
  for (const h of hours) {
    const dry = share(h, "dry");
    if (dry <= 0.02) continue;
    const x0 = X(h.t), x1 = X(h.t + H1), xs = [];
    for (let x = x0; x < x1; x += 2) xs.push(x);
    xs.push(x1);
    const up = xs.map((x) => [x, valueAt(hiPts, x)]).filter((q) => q[1] != null);
    const dn = xs.map((x) => [x, valueAt(loPts, x)]).filter((q) => q[1] != null).reverse();
    if (up.length && dn.length)
      s += `<path d="M${[...up, ...dn].map(([x, v]) => `${x.toFixed(1)} ${Y(v).toFixed(1)}`).join("L")}z" fill="${COL.dry}" fill-opacity="${(0.18 * Math.min(1, dry / 0.5)).toFixed(3)}"/>`;
  }
  const drawEdge = (segs, col, mode, up) => {
    for (const pts of segs) for (let j = 1; j < pts.length; j++) {
      const [x0, v0] = pts[j - 1], [x1, v1] = pts[j], y0 = Y(v0), y1 = Y(v1);
      if (x1 - x0 < 0.5) { // a step: strong when the mode ran on both sides of it
        if (Math.abs(y0 - y1) < 0.5) continue;
        const on = Math.min(share(at(tOf(x0) - 60), mode), share(at(tOf(x0) + 60), mode));
        s += `<path d="M${x0} ${y0}V${y1}" stroke="${col}" stroke-width="2" opacity="${(0.35 + 0.65 * on).toFixed(2)}"/>`;
        continue;
      }
      const on = share(at(tOf((x0 + x1) / 2)), mode);
      if (on > 0.02) {
        const f = up ? -FADE : FADE;
        s += `<path d="M${x0} ${y0}L${x1} ${y1}L${x1} ${y1 + f}L${x0} ${y0 + f}z" fill="url(#${uid}${up ? "fc" : "fh"})" opacity="${on.toFixed(2)}" pointer-events="none"/>`;
      }
      s += `<path d="M${x0} ${y0}L${x1} ${y1}" stroke="${col}" stroke-width="2" fill="none" opacity="${(0.35 + 0.65 * on).toFixed(2)}"/>`;
    }
  };
  drawEdge(hiPts, COL.cool, "cool", true);
  drawEdge(loPts, COL.heat, "heat", false);
  // the temperature: each hour's range as a ribbon, its mean as the line (broken where an hour is missing)
  let run = [];
  const flush = () => {
    if (run.length > 1) {
      const pt = ([t, v], i) => `${X(t).toFixed(1)} ${Y(v).toFixed(1)}`;
      s += `<path d="M${run.map(([t, T]) => pt([t, T[2]])).join("L")}L${run.slice().reverse().map(([t, T]) => pt([t, T[0]])).join("L")}z" fill="var(--primary-text-color)" opacity=".14" pointer-events="none"/>`;
      s += `<path d="M${run.map(([t, T]) => pt([t, T[1]])).join("L")}" fill="none" stroke="var(--primary-text-color)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    }
    run = [];
  };
  hours.forEach((h, i) => {
    if (!h.T || (i && h.t - hours[i - 1].t > H1)) flush();
    if (h.T) run.push([h.t + H1 / 2, h.T]);
  });
  flush();
  // one tooltip per hour
  for (const h of hours) {
    const ran = [["heat", "Heating"], ["cool", "Cooling"], ["dry", "Drying"]].filter(([k]) => share(h, k) > 0.02).map(([k, w]) => `${w} ${Math.round(share(h, k) * 60)} min`);
    const tip = [h.T ? `Hourly: ${deg(h.T[1])} (${num(h.T[0])}–${deg(h.T[2])})` : "", ...ran].filter(Boolean).join(", ");
    if (tip) s += `<rect x="${X(h.t)}" y="0" width="${X(h.t + H1) - X(h.t)}" height="100%" fill="transparent" data-tip="${esc(tip)}"/>`;
  }
  return `<clipPath id="${uid}hc"><rect x="-1" y="-50" width="${Math.max(0, X(until) + 1)}" height="1000"/></clipPath><g clip-path="url(#${uid}hc)">${s}</g>`;
}

// The room graph: the band and what moved it, the temperature, the natural change and the prediction.
// o: { d, zone, now, a, b, W, TOP, H, uid, f (°F), labels (the values of the edges in force), natural (false: no
// natural change line) }.
function roomGraph(o) {
  const { d, zone, now, a, b, W, TOP, H, uid } = o;
  const naturalPts = o.natural === false ? [] : zone.natural || [];
  const X = (t) => ((t - a) / (b - a)) * W;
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

    // Older hours (the hourly statistics), up to where the full detail starts.
    const detailFrom = hist[0]?.t ?? now;
    const hours = (zone.hours || []).filter((h) => h.t + 3600 > a && h.t < detailFrom);
    // Scale to the home band (nudged); a widened band is clipped at the graph's edges.
    const temps = hist.filter((p) => p.t >= a && p.T != null).map((p) => p.T)
      .concat(hours.flatMap((h) => [...(h.T ? [h.T[0], h.T[2]] : []), ...(h.lo ? [h.lo[1]] : []), ...(h.hi ? [h.hi[1]] : [])]))
      .concat(pred.filter((p) => p.T != null).map((p) => p.T), naturalPts.map((p) => p[1]));
    const vals = temps.concat(segs.flatMap(({ p }) => {
      const home = p.h || p.b, n = p.n || 0;
      return [home[0] + n, home[1] + n];
    }));
    // At least 8 °C (14 °F) tall, with the band in force now in the middle where the data allows.
    const span = o.f ? 14 : 8;
    const [lo, hi] = fitSpan(Math.min(...vals) - 0.6, Math.max(...vals) + 0.6, span, last?.b ? (last.b[0] + last.b[1]) / 2 : null);
    const Hh = H + 14;
    const Y = (v) => TOP + ((hi - Math.max(lo, Math.min(hi, v))) / (hi - lo)) * (H - TOP);

    let s = `<defs>${grad(`${uid}fc`, COL.cool, true)}${grad(`${uid}fh`, COL.heat, false)}${grad(`${uid}fau`, COL.heat_cool, true)}${grad(`${uid}fad`, COL.heat_cool, false)}
      ${stripes(`${uid}sc`, COL.cool)}${stripes(`${uid}sh`, COL.heat)}${maskGrad(`${uid}gu`, true)}${maskGrad(`${uid}gd`, false)}
      <mask id="${uid}mu" maskContentUnits="objectBoundingBox"><rect width="1" height="1" fill="url(#${uid}gu)"/></mask>
      <mask id="${uid}md" maskContentUnits="objectBoundingBox"><rect width="1" height="1" fill="url(#${uid}gd)"/></mask>
      ${stripes(`${uid}aw`, "rgba(var(--rgb-primary-text-color, 33, 33, 33), .10)")}</defs>`;
    s += hourlyLayer({ hours, X, Y, until: detailFrom, uid });

    // Band drawing (agreed design):
    //  - Striped: the band was loosened (nobody home, the loose side of a nudge).
    //  - Tinted, with the act's icon: an act tightened an edge (free energy, pre-conditioning, a nudge, arriving soon,
    //    a manual change). The tint shows only while that side's mode runs; the icon stays. A thin dashed line in the
    //    side's colour marks where the edge would be from the schedule and presence alone (the base), steps included.
    //  - The edge in force is the 2 px line: strong with its fade while that mode runs, faint otherwise.
    //  - A striped fade: the room wanted heating or cooling that didn't run (waiting, lockout, control off, paused).
    const SIZE = 18, regions = [], labs = [];
    const addRegion = (key, x, w, cy, ic, c, t) => {
      const r = regions.find((r) => r.key === key && Math.abs(r.x + r.w - x) < 0.5);
      if (r) r.w += w;
      else regions.push({ key, x, w, cy, ic, c, t });
    };
    const P = 6 * Math.SQRT2; // dashes in phase with the 45° stripes, so the two don't moiré
    let prevTop = null, prevBot = null, prevBase = null, prevEnd = null;
    // How long each side's mode has been running up to the start of a segment, and keeps running from it.
    // A step in an edge is drawn strong only when the mode runs for at least STEADY on both sides of it.
    const STEADY = 600;
    const steady = (side) => {
      const on = segs.map((g) => shown(g.p, g.c) === side), n = segs.length;
      const before = new Array(n).fill(0), after = new Array(n).fill(0);
      for (let i = 1; i < n; i++) if (on[i - 1]) before[i] = before[i - 1] + segs[i - 1].b - segs[i - 1].a;
      for (let i = n - 1; i >= 0; i--) if (on[i]) after[i] = (after[i + 1] || 0) + segs[i].b - segs[i].a;
      return on.map((v, i) => v && before[i] >= STEADY && after[i] >= STEADY);
    };
    const coolStep = steady("cool"), heatStep = steady("heat");
    for (const [i, g] of segs.entries()) {
      const { p, c } = g;
      const x = X(g.a), w = X(g.b) - X(g.a);
      if (w <= 0) continue;
      const mode = shown(p, c), cool = mode === "cool", heat = mode === "heat";
      const B = p.b, home = p.h || p.b, n = p.n || 0, N = [home[0] + n, home[1] + n];
      // The base: the band from the schedule and presence alone (no nudge, no act). Arriving counts as away.
      const base = p.pr === "away" ? [B[0] - n, B[1] - n] : p.pr === "arriving" && p.aw ? p.aw : home;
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
        if (hh < 0.5 && (edge < lo || edge > hi)) return; // all of it beyond the graph's edge: no icon under the axis
        // Too thin for the icon: beside the edge, outside the band, or inside it when that would leave the graph.
        const fits = hh >= SIZE + 4, out = side === "top" ? Y(edge) - 4 - SIZE / 2 : Y(edge) + 4 + SIZE / 2;
        const inside = side === "top" ? Y(edge) + 4 + SIZE / 2 : Y(edge) - 4 - SIZE / 2;
        const cy = fits ? y + hh / 2 : out - SIZE / 2 < 0 || out + SIZE / 2 > H ? inside : out;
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
      }
      // a nudge tightens one side (tinted, arrow) and loosens the other (striped); away, it moves the away band
      const from = p.pr === "away" ? base : home;
      if (n < 0) {
        tint(B[1], from[1], COL.cool, MDI.arrowDown, `Nudged cooler: ${deg(B[1])}`, "top", B[1], cool);
        hatch(N[0], home[0], `Nudged cooler: ${deg(N[0])}`);
      } else if (n > 0) {
        tint(from[0], B[0], COL.heat, MDI.arrowUp, `Nudged warmer: ${deg(B[0])}`, "bot", B[0], heat);
        hatch(home[1], N[1], `Nudged warmer: ${deg(N[1])}`);
      }
      // an act moved where heating or cooling starts: free energy, pre-conditioning or cheaper power
      if (p.e) {
        const pre = p.a === "pre", price = p.a === "price", ic = pre ? MDI.clockFast : price ? MDI.currencyUsd : MDI.lightning;
        const why = (verb) => (pre ? `Pre-${verb}` : price ? "Cheaper power" : "Free energy");
        if (p.e[1] < top - 0.01) {
          tint(p.e[1], top, COL.cool, ic, `${why("cooling")}: ${deg(p.e[1])}`, "top", p.e[1], cool);
          top = p.e[1];
        }
        if (p.e[0] > bot + 0.01) {
          tint(bot, p.e[0], COL.heat, ic, `${why("heating")}: ${deg(p.e[0])}`, "bot", p.e[0], heat);
          bot = p.e[0];
        }
        // pre-conditioning for the next band moves the far edge out to that band's (striped, loosened)
        if (pre && p.e[1] > top + 0.01) {
          hatch(top, p.e[1], `Pre-heating: ${deg(p.e[1])}`);
          top = p.e[1];
        }
        if (pre && p.e[0] < bot - 0.01) {
          hatch(p.e[0], bot, `Pre-cooling: ${deg(p.e[0])}`);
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
          } else hatch(top, manual, t);
          top = manual;
          dashBot = true;
        } else if (heat) {
          if (manual > bot) {
            tint(bot, manual, COL.heat, MDI.thermostat, t, "bot", manual);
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
      // The base, dashed, where an act holds the edge in force tighter than it; a step in the base is dashed too
      // wherever either side of it is dashed (an act starting with a schedule change, a schedule change ending one).
      // (not where both are beyond the graph's edge)
      const tight = [bot > base[0] + 0.01 && Y(base[0]) - Y(bot) > 0.5, top < base[1] - 0.01 && Y(top) - Y(base[1]) > 0.5];
      const joined = prevEnd != null && Math.abs(X(prevEnd) - x) < 0.5;
      [[0, COL.heat], [1, COL.cool]].forEach(([k, col]) => {
        if (tight[k]) dash(base[k], col);
        if (joined && (tight[k] || prevBase.tight[k]) && Math.abs(Y(prevBase.v[k]) - Y(base[k])) > 0.5) {
          const y0 = Math.min(Y(prevBase.v[k]), Y(base[k])), y1 = Math.max(Y(prevBase.v[k]), Y(base[k])), off = (((x + y0) % P) + P) % P;
          s += `<path d="M${x} ${y0}V${y1}" stroke="${col}" stroke-width="1" stroke-dasharray="${P / 2} ${P / 2}" stroke-dashoffset="${off}" opacity=".8"/>`;
        }
      });
      prevBase = { v: base, tight };
      prevEnd = g.b;
      // fades and the edges in force
      if (cool) s += `<rect x="${x}" y="${Y(top) - FADE}" width="${w}" height="${FADE}" fill="url(#${uid}fc)" pointer-events="none"/>`;
      if (heat) s += `<rect x="${x}" y="${Y(bot)}" width="${w}" height="${FADE}" fill="url(#${uid}fh)" pointer-events="none"/>`;
      // The step from the previous segment is strong only when the mode runs steadily on both sides of it.
      const edge = (from, to, col, on, step, dashed) => {
        const y0 = Y(to), off = (((x + y0) % P) + P) % P;
        if (dashed) {
          s += `<path d="M${x} ${y0}H${x + w}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="${P / 2} ${P / 2}" stroke-dashoffset="${off}" opacity=".6"/>`;
          return;
        }
        if (step === on) {
          s += `<path d="M${x} ${Y(from)}V${y0}H${x + w}" fill="none" stroke="${col}" stroke-width="2" opacity="${on ? 1 : 0.35}"/>`;
          return;
        }
        if (Math.abs(Y(from) - y0) > 0.5) s += `<path d="M${x} ${Y(from)}V${y0}" fill="none" stroke="${col}" stroke-width="2" opacity=".35"/>`;
        s += `<path d="M${x} ${y0}H${x + w}" fill="none" stroke="${col}" stroke-width="2"/>`;
      };
      edge(prevTop ?? top, top, COL.cool, cool, coolStep[i], dashTop);
      edge(prevBot ?? bot, bot, COL.heat, heat, heatStep[i], dashBot);
      if (o.labels) {
        if (cool && !dashTop) labs.push({ side: "top", v: top, x, w, ahead: !!g.ahead });
        if (heat && !dashBot) labs.push({ side: "bot", v: bot, x, w, ahead: !!g.ahead });
        if (mode === "heat_cool" && p.hs != null) labs.push({ side: "top", v: p.hs, x, w, ahead: !!g.ahead });
      }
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
    // The values of the edges in force, at the start of each run (dialog only).
    const runsOf = [];
    for (const l of labs) {
      const r = runsOf[runsOf.length - 1];
      if (r && r.side === l.side && r.v === l.v && Math.abs(r.x + r.w - l.x) < 0.5) r.w += l.w;
      else runsOf.push({ ...l });
    }
    for (const r of runsOf) {
      if (r.w < 30) continue;
      const ty = r.side === "top" ? Y(r.v) - 5 : Y(r.v) + 14;
      s += `<text class="val" x="${r.x + 4}" y="${ty}"${r.ahead ? ' opacity=".6"' : ""}>${esc(deg(r.v))}</text>`;
    }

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
      const natural = [[now, lastT], ...naturalPts.filter((q) => q[0] > now && q[0] <= b)];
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
  return { s, Hh, X, last, controlAt };
}

// The room's mode now, its temperature and its band.
// The room's temperature now: its sensor, else the head's own reading, else the last cycle's. The timeline only
// moves once a cycle, and a cycle can run before the sensor is up (after a restart).
function liveTemp(hass, zone) {
  const val = (v) => (v == null || v === "" || isNaN(+v) ? null : +v);
  const sensor = hass?.states?.[zone?.temp_entity], head = hass?.states?.[zone?.climate_entity];
  const last = zone?.history?.[zone.history.length - 1];
  return val(sensor?.state) ?? val(head?.attributes?.current_temperature) ?? last?.T ?? null;
}

function roomInfo(g, unit, goal, temp = g.last?.T) {
  const { last, controlAt } = g;
  const mode = last ? shown(last, controlAt(last.t)) : "off";
  const goalTip = last?.w && last.g != null && (last.w === "cool" || last.w === "heat") && mode === last.w
    ? `${VERB[mode]} to ${deg(last.g)}` : VERB[mode] || "Idle";
  const band = last?.b;
  return `<div class="info"><span class="temp"><span class="mode">${htmlIcon(MODE_ICON[mode] || MDI.homeThermometer, MODE_ICON[mode] ? COL[mode] : "var(--state-icon-color)")}</span>
    <span class="value">${temp == null ? "–" : temp.toFixed(1)}</span><span class="unit">${esc(unit)}</span></span>
    ${goal != null ? goal : band ? `<span class="goal" data-tip="${esc(goalTip)}">${num(band[0])} – ${deg(band[1])}</span>` : ""}</div>`;
}

// The system's state at a point: the mode, the block type on the AC row and its tooltip.
function sysState(zones, sp, zps) {
  const c = sp.c || "off";
  const running = zones.filter((z, i) => zps[i] && RUNNING.includes(shown(zps[i], c)));
  let mode = c === "active" ? sp.m || "off" : running.length ? shown(zps[zones.indexOf(running[0])], c) : "off";
  if (mode !== "off" && !running.length) running.push(...zones.filter((z, i) => zps[i]?.m === mode));
  let type = null;
  if (mode === "off") type = zps.some((p) => p?.ho) ? "hold" : null;
  else if (sp.s && (mode === "cool" || mode === "heat")) type = "free";
  else if (running.some((z) => zps[zones.indexOf(z)]?.a === "pre")) type = "pre";
  else if (running.some((z) => zps[zones.indexOf(z)]?.a === "price")) type = "price";
  else type = mode;
  const who = running.map((z) => z.name);
  let tip = "";
  if (type === "hold") tip = `Holding off: ${join(zones.filter((z, i) => zps[i]?.ho).map((z) => z.name))} will return to the band without AC`;
  else if (type === "free") tip = `${VERB[mode]} ${join(who)} on free energy`;
  else if (type === "pre") tip = `Pre-${VERB[mode].toLowerCase()} ${join(who)}`;
  else if (type === "price") tip = `${VERB[mode]} ${join(who)}, moved for the power price`;
  else if (type) tip = `${VERB[mode] || mode} ${join(who)}`;
  return { type, tip, mode };
}

const ENERGY_BLOCK_ICON = { curtailed: MDI.flash, negative: MDI.flash, ...ENERGY_ICON };

// The optimiser's rows: AC, one per room, energy. o: { d, now, a, b, W, L (row labels drawn inside when > 0), R, uid,
// big (the dialog: taller rows, the target temperature on each room's runs, icons on the energy row) }.
function optGraph(o) {
  const { d, now, a, b, W, L, R, uid, big } = o;
  const X = (t) => L + ((Math.max(a, Math.min(b, t)) - a) / (b - a)) * (W - L - R);
  const zones = d.zones, sysHist = d.system.history;
  const byTime = zones.map((z) => new Map(z.history.map((p) => [p.t, p])));
  const state = (sp, zps) => sysState(zones, sp, zps);
  const SYS = big ? 26 : 18, LANE = big ? 18 : 5, LSTEP = big ? 26 : 14, EH = big ? 20 : 8;
  const rows = [];
  let s = `<defs>${stripes(`${uid}ctl`, "rgba(var(--rgb-primary-text-color, 33, 33, 33), .35)")}</defs>`;
  const label = (text, y, h) => {
    rows.push({ text, y, h });
    if (L) s += `<text x="12" y="${y + h / 2 + 3.5}">${esc(text)}</text>`;
  };
  let y = 4;
  // AC row: one block per run of the same state, rounded only at the ends of touching runs; the prediction faded.
  label("AC", y, SYS);
  s += `<rect x="${L}" y="${y}" width="${Math.max(0, X(now) - L)}" height="${SYS}" rx="3" fill="${COL.track}"/>`;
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
  const ICON = big ? 16 : 13;
  for (const [ba, bb, type, tip, pred] of blocks) {
    const ic = AC_ICON[type];
    if (!ic || X(bb) - X(ba) < ICON + 4) continue;
    s += `<g opacity="${pred ? 0.6 : 1}">${icon(ic, (X(ba) + X(bb)) / 2, y + SYS / 2, ICON, type === "hold" ? "var(--secondary-text-color)" : "#fff", tip)}</g>`;
  }
  y += SYS + 6;

  // One row per room: when it needed heating or cooling (faded when it wasn't served), and schedule changes ahead.
  // In the dialog each run also shows the room's target.
  const controlAt = new Map(sysHist.map((p) => [p.t, p.c]));
  const inside = (x0, x1, g, onColour, faded) => (big && g != null && x1 - x0 >= 30
    ? `<text class="in" x="${(x0 + x1) / 2}" y="${y + 1 + LANE / 2 + 4}" text-anchor="middle" style="fill:${onColour ? "#fff" : "var(--primary-text-color)"}"${faded ? ' opacity=".7"' : ""}>${esc(deg(g))}</text>` : "");
  for (const z of zones) {
    label(z.name, y + 1, LANE);
    const zh = z.history.slice(Math.max(0, z.history.findIndex((p) => p.t > a) - 1));
    const needs = (w) => `${z.name} needs ${VERBING[w] || w}`;
    const items = []; // {x0, x1, w, g, attrs, solid}
    // Drying has no target of its own (it holds the room's temperature, which moves every cycle): no label, one block.
    const goal = (p) => (big && p.w !== "dry" ? p.g ?? null : null);
    runs(zh, (p) => (p.w ? `${p.w}|${shown(p, controlAt.get(p.t) || "off") === p.w ? 1 : 0}|${goal(p) ?? ""}` : ""), now).forEach(([s0, e0, k]) => {
      if (!k || e0 <= a) return;
      const [w, served, g] = k.split("|");
      const x0 = X(s0), x1 = X(s0) + Math.max(2, X(e0) - X(s0));
      items.push({ x0, x1, w, g: g === "" ? null : +g, solid: served === "1",
        attrs: `fill="${COL[w] || COL.cool}" opacity="${served === "1" ? 1 : 0.35}" data-tip="${esc(needs(w) + (g ? `: ${deg(+g)}` : "") + (served === "1" ? "" : ` (AC not ${VERBING[w] || w})`))}"` });
    });
    let pt = now, prevBand = (zh[zh.length - 1]?.h || zh[zh.length - 1]?.b || []).join(), diamonds = "";
    const ahead = [];
    const dy = y + 1 + LANE / 2 - 4.5;
    for (const p of z.prediction || []) {
      if (pt >= b) break;
      const last = ahead[ahead.length - 1];
      const g = goal(p);
      if (p.w && last && last[2] === p.w && last[3] === g && last[1] === pt) last[1] = p.t;
      else if (p.w) ahead.push([pt, p.t, p.w, g]);
      const band = p.h || p.b;
      if (band && prevBand && band.join() !== prevBand && p.t <= b)
        diamonds += `<path d="M${X(p.t)} ${dy}l4 4.5l-4 4.5l-4 -4.5z" fill="var(--secondary-text-color)" data-tip="${esc(`Schedule change: ${num(band[0])} – ${deg(band[1])}`)}"/>`;
      if (band) prevBand = band.join();
      pt = p.t;
    }
    for (const [p0, p1, w, g] of ahead) {
      const x0 = X(p0), x1 = X(p0) + Math.max(2, X(Math.min(p1, b)) - X(p0));
      items.push({ x0, x1, w, g, solid: false, pred: true,
        attrs: `fill="${COL[w] || COL.cool}" opacity=".4" data-tip="${esc(`Prediction: ${needs(w)}${g != null ? `: ${deg(g)}` : ""}`)}"` });
    }
    // Touching runs of the same mode and target read as one block with one label. The label sits on the widest
    // stretch of one shade (served, waiting or predicted), so a faded start or end doesn't pull it off centre.
    // A different target starts a new block: a 2 px gap between them, with square corners at the gap (same mode).
    const touch = (p, q) => Math.abs(q.x0 - p.x1) < 0.5 && p.w === q.w;
    let texts = "", group = [];
    const flush = () => {
      if (!group.length) return;
      const pieces = [];
      for (const q of group) {
        const last = pieces[pieces.length - 1];
        if (last && last.solid === q.solid && last.pred === !!q.pred) last.x1 = q.x1;
        else pieces.push({ x0: q.x0, x1: q.x1, solid: q.solid, pred: !!q.pred });
      }
      const at = pieces.reduce((m, q) => (q.x1 - q.x0 > m.x1 - m.x0 ? q : m));
      texts += inside(at.x0, at.x1, group[0].g, at.solid, at.pred);
      group = [];
    };
    items.sort((p, q) => p.x0 - q.x0).forEach((q, i) => {
      const p = items[i - 1];
      if (p && touch(p, q) && p.g === q.g) group.push(q);
      else {
        flush();
        if (big && p && touch(p, q) && p.g !== q.g) {
          p.x1 -= 1;
          q.x0 += 1;
        }
        group.push(q);
      }
    });
    flush();
    const lane = items.map((q) => [q.x0, q.x1, q.attrs, q.solid]);
    s += blockRow(lane, y + 1, LANE, big ? 4 : 2.5, `${uid}z${zones.indexOf(z)}_`, big ? 2.5 : 1) + texts + diamonds;
    y += LSTEP;
  }

  // Energy row: free energy (the only energy input that changes a decision) in green, surplus being exported or
  // stored in blue, grid import and the battery supplying the house as blocks in the track colour; balanced (nothing
  // flowing in or out) and unknown have no block. Gaps between blocks, snapped to the 5-minute cycle. Blocks too
  // narrow to see are folded into the one before when they share its colour. The dialog adds icons.
  y += 2;
  const SPACE = 1.5;
  label("Energy", y, EH);
  const cat = (p) => (p.f ? (p.en === "curtailed" ? "curtailed" : "negative") : p.en || "unknown");
  const slots = [];
  for (let t = Math.ceil(a / 300) * 300, i = 0, cur = null; t < now; t += 300) {
    while (i < sysHist.length && sysHist[i].t <= t) cur = sysHist[i++];
    slots.push({ t, v: cur && t - cur.t < GAP ? cat(cur) : "unknown" });
  }
  const isFree = (v) => v === "curtailed" || v === "negative";
  const fill = (v) => (v === "unknown" || v === "balanced" ? null : isFree(v) ? COL.free : ENERGY_BLUE.has(v) ? COL.surplus : COL.faint);
  // A blank of up to two cycles between two runs of one state is bridged: a state near a threshold (a battery
  // supplying about as much as the house uses) would otherwise flicker in and out.
  const rs = runs(slots, (p) => p.v, now);
  for (let i = 1; i < rs.length - 1; i++) {
    if (!fill(rs[i][2]) && rs[i][1] - rs[i][0] <= 600 && fill(rs[i - 1][2]) && rs[i - 1][2] === rs[i + 1][2]) rs[i][2] = rs[i - 1][2];
  }
  const merged = [];
  for (const r of rs) {
    const prev = merged[merged.length - 1];
    if (prev && fill(r[2]) && (r[2] === prev[2] || (!isFree(r[2]) && fill(r[2]) === fill(prev[2]) && X(r[1]) - X(r[0]) < 3))) prev[1] = r[1];
    else merged.push([...r]);
  }
  // Touching blocks of one colour share an outline: square corners at the gap between them, as in the room rows.
  const byFill = new Map();
  let icons = "";
  for (const [s0, e0, v] of merged) {
    if (!fill(v)) continue;
    const w = X(e0) - X(s0) - SPACE;
    if (w <= 0) continue;
    const free = isFree(v);
    const tip = free ? (v === "curtailed" ? "Free energy: solar curtailed" : "Free energy: negative feed-in") : ENERGY[v] || v;
    const x0 = X(s0) + SPACE / 2;
    if (!byFill.has(fill(v))) byFill.set(fill(v), []);
    byFill.get(fill(v)).push([x0, x0 + w, `fill="${fill(v)}" data-tip="${esc(tip)}"`, false]);
    const ic = ENERGY_BLOCK_ICON[v];
    if (big && ic && w >= 22) icons += icon(ic, x0 + w / 2, y + EH / 2, 14, fill(v) === COL.faint ? "var(--secondary-text-color)" : "#fff", tip);
  }
  [...byFill.values()].forEach((blocks, k) => (s += blockRow(blocks, y, EH, big ? 3 : 2, `${uid}e${k}_`, SPACE + 0.25)));
  s += icons;
  y += EH + 2;
  return { s, y, rows, X, byTime };
}

// Now: the system mode, which rooms it is for, and the energy source.
function optInfo(d, byTime) {
  const zones = d.zones, sysHist = d.system.history;
  const lastSys = sysHist[sysHist.length - 1];
  const lastZ = zones.map((z) => z.history[z.history.length - 1]);
  const st = lastSys ? sysState(zones, lastSys, byTime.map((m) => m.get(lastSys.t))) : { type: null, mode: "off" };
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
  const en = lastSys?.f ? [COL.free, MDI.flash, "Free energy"] : lastSys?.en && ENERGY_ICON[lastSys.en]
    ? [ENERGY_BLUE.has(lastSys.en) ? COL.surplus : "var(--secondary-text-color)", ENERGY_ICON[lastSys.en], ENERGY[lastSys.en]] : null;
  return `<div class="now-row"><span class="big">${htmlIcon(bigIcon, bigCol, 28)}${esc(word)}</span>${pills}
    ${en ? `<span class="energy" data-tip="${esc(en[2])}">${htmlIcon(en[1], en[0], 18)}</span>` : ""}</div>`;
}

const CHIPS = {
  active: ["var(--primary-color)", MDI.robot, "Active", "Active control on"],
  off: ["var(--secondary-text-color)", MDI.eye, "Observing", "Active control off"],
  paused: ["var(--state-climate-heat-cool-color, #ffc107)", MDI.pause, "Paused", "Paused after a manual change"],
};
const chipHTML = (control) => {
  const c = CHIPS[control];
  return c ? `<span class="chip" style="--chip:${c[0]}" data-tip="${esc(c[3])}">${htmlIcon(c[1], "currentColor", 16)}${esc(c[2])}</span>` : "";
};

// ========================================================================================= controls
// The optimiser's entities on the same device as `entityId`, by translation key.
function deviceEntities(hass, entityId) {
  const dev = hass?.entities?.[entityId]?.device_id, out = {};
  if (!dev) return out;
  for (const e of Object.values(hass.entities)) if (e.device_id === dev && e.platform === "ac_optimiser" && e.translation_key) out[e.translation_key] = e.entity_id;
  return out;
}
// The optimiser's own entities: Active control, resume, clear all nudges; and every room's comfort target.
function hubEntities(hass) {
  const out = { comfort: [] };
  for (const e of Object.values(hass?.entities || {})) {
    if (e.platform !== "ac_optimiser") continue;
    if (e.translation_key === "comfort_target") out.comfort.push(e.entity_id);
    else if (["control", "resume_control", "clear_nudges"].includes(e.translation_key)) out[e.translation_key] = e.entity_id;
  }
  return out;
}
const nudgeShift = (st) => (st?.attributes?.nudges || []).reduce((sum, n) => sum + n.delta, 0);

// A room's nudge state, from its comfort target.
function nudgeState(hass, entityId) {
  const ids = deviceEntities(hass, entityId), st = hass?.states?.[ids.comfort_target];
  if (!st || st.attributes.low == null) return null;
  const a = st.attributes, shift = nudgeShift(st);
  const until = (a.nudges || []).map((n) => n.until).sort().pop();
  const tip = shift ? `Nudged ${num(Math.abs(shift))}° ${shift > 0 ? "warmer" : "cooler"} until ${clock(hass).label(Date.parse(until) / 1000)}` : "As scheduled";
  return { ids, st, a, shift, tip, left: shift ? timeLeft(until) : "", unit: hass.config?.unit_system?.temperature || "°C" };
}

// Time until an ISO time, as H:mm.
function timeLeft(iso) {
  const t = Date.parse(iso);
  if (!(t > 0)) return "";
  const m = Math.max(0, Math.ceil((t - Date.now()) / 60000));
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
}
// The band in force. While nudged it takes the heating or cooling colour and is a button: tap it to go back to the
// schedule. It keeps a fixed width so the − and + either side don't move.
// With `time`, the time left shows small under the band. With `open`, the band opens the Nudge popup instead, and
// shows a faint ± in the arrows' place while not nudged, as wide as one triangle.
function bandButton(n, text, cls, { time = false, open = false } = {}) {
  const c = n.shift > 0 ? COL.heat : n.shift < 0 ? COL.cool : null;
  const mark = n.shift ? nudgeArrows(n.shift) : open ? `<svg class="arrows pm" viewBox="3.43 -1.71 17.14 27.43" aria-hidden="true"><path fill="currentColor" d="${MDI.plusMinus}"/></svg>` : "";
  const inner = `<span>${text}${mark}</span>${time && n.left ? `<span class="left">${n.left}</span>` : ""}`;
  const style = c ? ` style="color:${c}"` : "";
  if (open) return `<button class="band ${cls}"${style} data-nudge aria-haspopup="true" aria-label="${esc(`Nudge. ${n.tip}`)}" data-tip="${esc(`${n.tip}. Tap to nudge`)}">${inner}</button>`;
  if (!n.shift) return `<span class="band ${cls}" data-tip="${esc(n.tip)}">${inner}</span>`;
  return `<button class="band ${cls}"${style} data-press="${esc(n.ids.clear_zone_nudges || "")}" aria-label="${esc(`${n.tip}. Back to the schedule`)}" data-tip="${esc(`${n.tip}. Tap to go back to the schedule`)}">${inner}</button>`;
}

// How far the band is nudged: one to three stacked triangles, up for warmer and down for cooler, or for four degrees
// or more one tall three-tier triangle. In the band's colour, 1em tall.
function nudgeArrows(shift) {
  const k = Math.max(1, Math.round(Math.abs(shift)));
  let d;
  if (k >= 4) d = "M5 0.5L9 6.5H6L9 11H6L9 15.5H1L4 11H1L4 6.5H1Z";
  else {
    const h = 4, gap = 1.5, top = (16 - (k * h + (k - 1) * gap)) / 2;
    d = Array.from({ length: k }, (_, i) => { const y = top + i * (h + gap); return `M5 ${y}L8.5 ${y + h}H1.5Z`; }).join("");
  }
  return `<svg class="arrows" viewBox="0 0 10 16" aria-hidden="true"><path fill="currentColor" d="${d}"${shift < 0 ? ' transform="matrix(1 0 0 -1 0 16)"' : ""}/></svg>`;
}
const minusButton = (n, cls, size) => `<button class="${cls}" data-press="${esc(n.ids.nudge_cooler || "")}" aria-label="Cooler" data-tip="Cooler">${htmlIcon(MDI.minus, "currentColor", size)}</button>`;
const plusButton = (n, cls, size) => `<button class="${cls}" data-press="${esc(n.ids.nudge_warmer || "")}" aria-label="Warmer" data-tip="Warmer">${htmlIcon(MDI.plus, "currentColor", size)}</button>`;

// On the targets card: flat buttons, as a card's other actions, either side of the band and its nudge.
function flatTargets(hass, entityId) {
  const n = nudgeState(hass, entityId);
  if (!n) return null;
  return `<span class="fctl">${minusButton(n, "fb", 20)}${bandButton(n, `${num(n.a.low)} – ${num(n.a.high)} ${esc(n.unit)}`, "goal")}${plusButton(n, "fb", 20)}</span>`;
}

// On the room card, in the temperature's row: − band + when that fits (the card checks after drawing). Otherwise
// the band alone, as a button that opens − band + in a small popup. Both show the time left while nudged.
function roomTargets(hass, entityId, compact = false) {
  const n = nudgeState(hass, entityId);
  if (!n) return null;
  const text = `${num(n.a.low)} – ${deg(n.a.high)}`;
  if (compact) return `<span class="cctl">${bandButton(n, text, "crange", { time: true, open: true })}</span>`;
  return `<span class="cctl wide">${minusButton(n, "fb small", 18)}${bandButton(n, text, "crange", { time: true })}${plusButton(n, "fb small", 18)}</span>`;
}

// In a dialog: HA's number buttons on their background.
function targetControls(hass, entityId) {
  const n = nudgeState(hass, entityId);
  if (!n) return "";
  return `<div class="controls"><div class="group numbtns">${minusButton(n, "nb", 16)}
    <div class="nbv">${bandButton(n, `${num(n.a.low)} – ${num(n.a.high)} ${esc(n.unit)}`, "dband", { time: true })}</div>${plusButton(n, "nb", 16)}</div></div>`;
}

// Active control, and when they apply: resume after a manual change, clear every nudge.
function systemControls(hass, control) {
  const ids = hubEntities(hass), sw = hass?.states?.[ids.control];
  if (!sw) return "";
  const on = sw.state === "on", nudged = ids.comfort.some((id) => nudgeShift(hass.states[id]) !== 0);
  const col = on ? "var(--state-switch-active-color, var(--amber-color, #ffc107))" : "var(--disabled-color, #bdbdbd)";
  return `<div class="controls">
    <button class="sw" role="switch" aria-checked="${on}" aria-label="Active control" data-toggle="${esc(ids.control)}" data-tip="Active control ${on ? "on" : "off"}" style="--sw:${col}">
      <span class="knob">${htmlIcon(MDI.robot, "currentColor", 20)}</span></button>
    ${control === "paused" && ids.resume_control ? `<button class="group cb text" data-press="${esc(ids.resume_control)}" data-tip="End the pause now">${htmlIcon(MDI.play, "currentColor", 20)}Resume</button>` : ""}
    <button class="group cb" data-press="${esc(ids.clear_nudges || "")}" aria-label="Clear all nudges" data-tip="Clear all nudges"${nudged ? "" : " disabled"}>${htmlIcon(MDI.restore, "currentColor", 20)}</button>
  </div>`;
}

// A press or toggle from any of the controls; true when the click was on one.
function act(hass, e) {
  const el = e.composedPath().find((n) => n.dataset?.press || n.dataset?.toggle);
  if (!el) return false;
  e.stopPropagation();
  if (el.disabled) return true;
  if (el.dataset.press) hass.callService("button", "press", {}, { entity_id: el.dataset.press });
  else hass.callService("switch", el.getAttribute("aria-checked") === "true" ? "turn_off" : "turn_on", {}, { entity_id: el.dataset.toggle });
  return true;
}

// The states a card's controls show: re-render when one of them changes.
function watched(hass, ids) {
  return ids.map((id) => hass?.states?.[id]?.last_updated || "").join("|");
}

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
      this._older = null;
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
    const dark = !!hass.themes?.darkMode, w = watched(hass, this._watch());
    if (first || dark !== this._dark || hass.locale !== this._locale || w !== this._watchKey) {
      this._watchKey = w;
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
    hideTip();
    const pop = this.shadowRoot.querySelector(".npop");
    if (pop?.matches(":popover-open")) pop.hidePopover();
  }

  _render() {
    this._renderCard();
    this._dialog?.refresh();
  }

  // Entities whose state the card (or its dialog) shows as controls.
  _watch() {
    return [];
  }

  // Tap or click: the larger view.
  _openDialog() {
    if (!this._data || this._error || this._dialog) return;
    hideTip();
    const dlg = document.createElement(DIALOG_TAG);
    document.body.appendChild(dlg);
    this._dialog = dlg;
    dlg.open(this, () => {
      this._dialog = null;
      this._older = null;
    });
  }

  // The dialog's data: the timeline with the older times loaded so far in front of it.
  _withOlder(d) {
    const o = this._older;
    if (!d || (!o?.system.length && !Object.keys(o?.hours || {}).length)) return d;
    const before = (pts, older) => {
      const t0 = pts[0]?.t ?? Infinity;
      return older.filter((p) => p.t < t0).concat(pts);
    };
    return {
      ...d,
      system: { ...d.system, history: before(d.system.history, o.system) },
      zones: d.zones.map((z) => ({ ...z, history: before(z.history, o.zones[z.id] || []), hours: o.hours[z.id] || [] })),
    };
  }

  // Older times for the dialog, a day at a time as it scrolls back: recorded by HA, then a room's hourly statistics
  // (or the sample log).
  async _loadOlder() {
    const hass = this._hass, d = this._data;
    if (!hass || !d) return;
    const o = (this._older ||= { system: [], zones: {}, hours: {}, from: d.system.history[0]?.t ?? d.now, done: false, busy: false });
    if (o.busy || o.done) return;
    o.busy = true;
    const start = o.from - 24 * 3600;
    try {
      const r = await hass.callWS({ type: "ac_optimiser/history", entity_id: this._config.entity, start: Math.floor(start), end: Math.ceil(o.from) });
      if (this._older !== o) return; // closed or another entity meanwhile
      o.system = r.system.concat(o.system);
      for (const [zid, pts] of Object.entries(r.zones || {})) o.zones[zid] = pts.concat(o.zones[zid] || []);
      for (const [zid, hrs] of Object.entries(r.hours || {})) o.hours[zid] = hrs.concat(o.hours[zid] || []);
      o.from = start;
      o.done = r.oldest == null || start <= r.oldest || start <= d.now - MAX_BACK;
    } catch (e) {
      o.done = true; // keep what there is
    }
    o.busy = false;
    this._dialog?.refresh();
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
      // Tooltips on hover; a tap or click opens the larger view.
      card.addEventListener("pointermove", (e) => {
        if (e.pointerType === "mouse") showTip(e);
      });
      card.addEventListener("pointerleave", () => hideTip());
      card.addEventListener("click", (e) => {
        if (act(this._hass, e)) return;
        const nudge = e.composedPath().find((n) => n.dataset?.nudge !== undefined);
        if (nudge) return this._openNudge(nudge);
        if (Date.now() - (this._nudgeClosed || 0) < 400) return; // the tap that closed the Nudge popup
        this._openDialog();
      });
    }
    const card = root.querySelector("ha-card");
    card.style.cssText = fadeVars(!!this._hass?.themes?.darkMode);
    return card;
  }

  _message(card, header, text) {
    card.innerHTML = `${header}<div class="warn">${esc(text)}</div>`;
  }
}

// ======================================================================================= room card
class RoomCard extends StatusCard {
  static defaults = { hours_back: 6, hours_ahead: 3, show_controls: false, show_natural: true };

  static getStubConfig(hass) {
    return { entity: findEntity(hass, "comfort_target") || "", hours_back: 6, hours_ahead: 3 };
  }

  static getConfigForm() {
    const form = configForm("Any of the room's AC Optimiser entities", 6, 3);
    form.schema.push({ name: "show_controls", default: false, selector: { boolean: {} } });
    form.schema.push({ name: "show_natural", default: true, selector: { boolean: {} } });
    const label = form.computeLabel;
    const LABEL = { show_controls: "Nudge controls", show_natural: "Natural change line" };
    form.computeLabel = (s) => LABEL[s.name] || label(s);
    return form;
  }

  getCardSize() {
    return 3;
  }

  _renderCard() {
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
    const g = roomGraph({ d, zone, now, a, b, W, TOP: 18, H: 92, uid: `r${this._uid}`, f: unit === "°F", natural: cfg.show_natural !== false });
    const goal = cfg.show_controls ? roomTargets(hass, cfg.entity) : null;
    this._nudgeWide = goal;
    card.innerHTML = `${header}${roomInfo(g, unit, goal, liveTemp(hass, zone))}
      <svg class="graph" viewBox="0 0 ${W} ${g.Hh}" width="${W}" height="${g.Hh}" style="margin-top:2px;margin-bottom:-1px">${g.s}${nowMark(g.X(now), g.Hh, W).svg}</svg>`;
    // − band + in one line when it fits next to the temperature; otherwise the band and the Nudge button.
    const info = card.querySelector(".info"), ctl = info?.querySelector(".cctl");
    const compact = !!ctl && info.scrollWidth > info.clientWidth + 1;
    if (compact) ctl.outerHTML = roomTargets(hass, cfg.entity, true);
    this._updateNudge(compact);
  }

  // The Nudge popup: − band +, under the Nudge button. It stays open while nudging, as the card redraws.
  _nudgePop() {
    let pop = this.shadowRoot.querySelector(".npop");
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "npop";
      pop.popover = "auto";
      pop.addEventListener("click", (e) => act(this._hass, e));
      pop.addEventListener("pointermove", (e) => {
        if (e.pointerType === "mouse") showTip(e, pop);
      });
      pop.addEventListener("pointerleave", () => hideTip(pop));
      pop.addEventListener("beforetoggle", (e) => {
        if (e.newState === "open") return;
        hideTip(pop);
        this._nudgeClosed = Date.now();
      });
      this.shadowRoot.append(pop);
    }
    return pop;
  }

  _openNudge() {
    hideTip();
    const pop = this._nudgePop();
    pop.innerHTML = this._nudgeWide || "";
    pop.showPopover();
    this._placeNudge();
    // It is placed once, so it closes when the page scrolls.
    const close = () => {
      if (pop.matches(":popover-open")) pop.hidePopover();
    };
    addEventListener("scroll", close, { capture: true, once: true, passive: true });
  }

  _updateNudge(compact) {
    const pop = this.shadowRoot.querySelector(".npop");
    if (!pop?.matches(":popover-open")) return;
    if (!compact || !this._nudgeWide) return pop.hidePopover();
    pop.innerHTML = this._nudgeWide;
    this._placeNudge();
  }

  // Under the Nudge button, right edges lined up; above it when there is no room below.
  _placeNudge() {
    const pop = this.shadowRoot.querySelector(".npop"), btn = this.shadowRoot.querySelector("[data-nudge]");
    if (!pop || !btn) return;
    const r = btn.getBoundingClientRect(), h = pop.offsetHeight, w = pop.offsetWidth;
    pop.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.right - w + 6))}px`;
    pop.style.top = `${r.bottom + 4 + h <= innerHeight - 8 ? r.bottom + 4 : Math.max(8, r.top - 4 - h)}px`;
  }

  _watch() {
    const ids = deviceEntities(this._hass, this._config?.entity), d = this._data;
    const zone = d?.zones?.find((z) => z.id === d.zone);
    return [ids.comfort_target, zone?.temp_entity, zone?.climate_entity].filter(Boolean);
  }

  // The larger view: 12 hours to a normal dialog's width; a wider dialog shows more, and older times scroll.
  _dialogView(viewW) {
    const hass = this._hass, cfg = this._config, d = this._withOlder(this._data);
    const zone = d?.zones?.find((z) => z.id === d.zone);
    if (!zone) return null;
    const unit = hass.config?.unit_system?.temperature || "°C";
    const now = this._now(), b = now + cfg.hours_ahead * 3600, pxPerS = NORMAL_W / (12 * 3600);
    const a = Math.min(zone.hours?.[0]?.t ?? Infinity, zone.history[0]?.t ?? now, b - viewW / pxPerS);
    const W = Math.round((b - a) * pxPerS);
    const g = roomGraph({ d, zone, now, a, b, W, TOP: 26, H: 236, uid: `rd${this._uid}`, f: unit === "°F", labels: true, natural: cfg.show_natural !== false });
    const Hh = g.Hh + 4, mark = nowMark(g.X(now), Hh, W);
    const svg = `<svg class="graph" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}">${g.s}${timeAxis({ a, b, X: g.X, y: Hh - 3, W, fmt: clock(hass), mark })}${mark.svg}</svg>`;
    return { crumb: "AC Optimiser", title: cfg.name || zone.name, info: roomInfo(g, unit, nudgeState(hass, cfg.entity) ? "" : null, liveTemp(hass, zone)), plot: svg, controls: targetControls(hass, cfg.entity), a, b, pxPerS, device: this._config.entity };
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

  _renderCard() {
    const hass = this._hass, cfg = this._config;
    if (!hass || !cfg) return;
    const card = this._card();
    const d = this._data;
    const name = cfg.name || "AC Optimiser";
    const header = `<div class="header">${htmlIcon(MDI.robot, "var(--state-icon-color)")}<div class="name">${esc(name)}</div>${chipHTML(d?.control)}</div>`;
    if (this._error) return this._message(card, header, this._error);
    if (!d) return this._message(card, header, "Loading…");
    const W = this.clientWidth;
    this._w = W;
    if (!W) return;
    const now = this._now(), a = now - cfg.hours_back * 3600, b = now + cfg.hours_ahead * 3600;
    const g = optGraph({ d, now, a, b, W, L: 84, R: 12, uid: `o${this._uid}`, big: false });
    // No clock times on the card (they are in the dialog); just "now".
    const Hh = g.y + 14;
    card.innerHTML = `${header}${optInfo(d, g.byTime)}
      <svg class="graph" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}" style="margin-bottom:-1px">${g.s}${nowMark(g.X(now), Hh, W).svg}</svg>`;
  }

  _watch() {
    const ids = hubEntities(this._hass);
    return [ids.control, ...ids.comfort];
  }

  // The larger view: 18 hours to a normal dialog's width; a wider dialog shows more, and older times scroll.
  static labelW = 96;
  _dialogView(viewW) {
    const hass = this._hass, cfg = this._config, d = this._withOlder(this._data);
    if (!d) return null;
    const now = this._now(), b = now + cfg.hours_ahead * 3600, pxPerS = (NORMAL_W - OptimiserCard.labelW) / (18 * 3600);
    const a = Math.min(d.system.history[0]?.t ?? now, b - viewW / pxPerS);
    const W = Math.round((b - a) * pxPerS);
    const g = optGraph({ d, now, a, b, W, L: 0, R: 0, uid: `od${this._uid}`, big: true });
    const Hh = g.y + 18, mark = nowMark(g.X(now), Hh, W);
    const svg = `<svg class="graph" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}">${g.s}${timeAxis({ a, b, X: g.X, y: Hh - 3, W, fmt: clock(hass), mark })}${mark.svg}</svg>`;
    const labels = `<svg class="graph" width="${OptimiserCard.labelW}" height="${Hh}">${g.rows.map((r) => `<text x="0" y="${r.y + r.h / 2 + 4}" class="row">${esc(r.text)}</text>`).join("")}</svg>`;
    return { crumb: "", title: cfg.name || "AC Optimiser", chip: "", info: optInfo(d, g.byTime), labels, plot: svg, controls: systemControls(hass, d.control), a, b, pxPerS, device: cfg.entity };
  }
}

// =========================================================================================== dialog
// The larger view a card opens: like HA's more-info dialog (close, breadcrumb and title, the device's settings), with
// HA's code-editor expand button for a wide view. Both widths draw at the same scale, so wide shows more time;
// older times scroll.
const DIALOG_TAG = "ac-optimiser-status-dialog";
const NORMAL_W = 532; // the plot width of a normal dialog: 580 px wide with 24 px padding, as more-info
const MAX_BACK = 31 * 24 * 3600; // how far back the dialog scrolls
const DIALOG_CSS = `
  :host { position: fixed; z-index: 8; }
  dialog { border: 0; padding: 0; margin: 40px auto auto; width: min(580px, calc(100vw - 32px)); max-width: none; max-height: calc(100% - 80px);
    border-radius: 24px; background: var(--ha-dialog-surface-background, var(--card-background-color, #fff)); color: var(--primary-text-color);
    display: flex; flex-direction: column; overflow: hidden; font: 14px/1.45 var(--ha-font-family-body, Roboto, Noto, sans-serif);
    box-shadow: rgba(0,0,0,.12) 0 6px 12px -3px, rgba(0,0,0,.2) 0 16px 32px -6px; }
  dialog.wide { width: calc(100vw - 32px); }
  dialog:not([open]) { display: none; }
  dialog:focus-visible { outline: none; } /* focused on open, as more-info, so no button shows a ring */
  dialog::backdrop { background: rgba(0, 0, 0, .32); }
  @media (max-width: 600px) {
    dialog, dialog.wide { width: 100vw; margin: auto 0 0; max-height: calc(100% - 48px); border-radius: 24px 24px 0 0; }
    .ib.wide { display: none; }
  }
  /* header measured from more-info: close 8 px in, breadcrumb 14/16 secondary over a 20/24 500 title, 48 px buttons */
  .top { display: flex; align-items: center; gap: 0; padding: 10px 8px 4px; flex: none; }
  .titles { flex: 1 1 auto; min-width: 0; margin: 0 4px 0 0; }
  .crumb { font-size: 14px; line-height: 16px; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .crumb:empty { display: none; }
  .title { font-size: 20px; font-weight: 500; line-height: 24px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .top .chip { margin-right: 4px; }
  .ib { position: relative; width: 48px; height: 48px; flex: none; border: 0; background: transparent; cursor: pointer; display: grid; place-items: center;
    color: var(--primary-text-color); border-radius: 9999px; padding: 0; }
  .ib::before { content: ""; position: absolute; inset: 4px; border-radius: 9999px; background: currentColor; opacity: 0; transition: opacity .15s; }
  .ib:hover::before { opacity: .12; }
  .ib:active::before { opacity: .2; }
  .ib:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -4px; }
  .ib svg { position: relative; }
  .ib[hidden] { display: none; }
  .body { padding: 0 24px 20px; overflow-y: auto; }
  .body .info, .body .now-row { padding-left: 0; padding-right: 0; }
  .plot { display: flex; margin-top: 10px; }
  .labels { flex: none; }
  /* Right to left, so the scroll position counts from "now": older times loading on the left don't move the view.
     The scrollbar sits in the dialog's bottom margin, below the clock times: an overlay scrollbar in the padding, a
     classic one under what is left of it (refresh sets the padding). */
  .scroller { flex: 1 1 auto; min-width: 0; overflow-x: auto; overscroll-behavior-x: contain; scrollbar-width: thin; direction: rtl;
    scrollbar-color: var(--scrollbar-thumb-color, rgba(128, 128, 128, .5)) transparent; padding-bottom: 14px; margin-bottom: -14px; }
  .scroller.drag { user-select: none; }
  .scroller > * { direction: ltr; }
  .scroller svg { display: block; }
  .controls-slot .controls { padding: 12px 0 4px; }
`;

class StatusDialog extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.wide = false;
  }

  open(card, onClosed) {
    Object.assign(this, { card, onClosed });
    const root = this.shadowRoot;
    root.innerHTML = `<style>${CSS}${DIALOG_CSS}</style><dialog tabindex="-1">
      <div class="top">
        <button class="ib" data-act="close" aria-label="Close">${htmlIcon(MDI.close)}</button>
        <div class="titles"><div class="crumb"></div><div class="title"></div></div>
        <span class="chip-slot"></span>
        <button class="ib wide" data-act="wide"></button>
        <button class="ib" data-act="settings" aria-label="Device settings" title="Device settings">${htmlIcon(MDI.cog)}</button>
      </div>
      <div class="body"><div class="info-slot"></div><div class="controls-slot"></div><div class="plot"><div class="labels"></div><div class="scroller"></div></div></div>
    </dialog>`;
    const dlg = (this._dlg = root.querySelector("dialog"));
    dlg.addEventListener("close", () => this._closed());
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg) dlg.close(); // the backdrop
    });
    root.querySelector('[data-act="close"]').addEventListener("click", () => dlg.close());
    root.querySelector('[data-act="wide"]').addEventListener("click", () => {
      this.wide = !this.wide;
      this.refresh(true);
    });
    root.querySelector('[data-act="settings"]').addEventListener("click", () => this._settings());
    root.querySelector(".controls-slot").addEventListener("click", (e) => act(this.card._hass, e));
    // Tooltips live inside the dialog: hover with a mouse, tap on a touch screen.
    dlg.addEventListener("pointermove", (e) => {
      if (e.pointerType === "mouse") showTip(e, dlg, false, this);
    });
    dlg.addEventListener("pointerleave", (e) => {
      if (e.pointerType === "mouse") hideTip(dlg); // a lifted finger also "leaves": keep the tapped tooltip
    });
    dlg.addEventListener("pointerup", (e) => {
      if (e.pointerType !== "mouse") showTip(e, dlg, true, this);
    });
    const sc = root.querySelector(".scroller");
    sc.addEventListener("scroll", () => {
      hideTip(dlg);
      this._nearStart();
    }, { passive: true });
    // Drag to scroll with a mouse; touch screens scroll natively. A drag doesn't count as a click.
    let drag = null, dragged = 0;
    sc.addEventListener("click", (e) => {
      if (Date.now() - dragged < 300) e.stopPropagation();
    }, { capture: true });
    sc.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" && e.button === 0) drag = { x: e.clientX, left: sc.scrollLeft, id: e.pointerId, moved: false };
    });
    sc.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x;
      if (!drag.moved && Math.abs(dx) < 4) return;
      if (!drag.moved) {
        drag.moved = true;
        sc.setPointerCapture(drag.id);
        sc.classList.add("drag");
      }
      sc.scrollLeft = drag.left - dx;
      e.stopPropagation(); // no tooltips while dragging
    });
    const end = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      if (drag.moved) dragged = Date.now();
      sc.classList.remove("drag");
      drag = null;
    };
    sc.addEventListener("pointerup", end);
    sc.addEventListener("pointercancel", end);
    dlg.showModal();
    dlg.focus({ focusVisible: false }); // as more-info: nothing shows a focus ring on open
    this.refresh(true);
  }

  // Redraw with fresh data. The view stays where it was: on "now" if it was there, else on the same time.
  refresh(reset = false) {
    const root = this.shadowRoot, dlg = this._dlg;
    if (!dlg?.open) return;
    dlg.classList.toggle("wide", this.wide);
    dlg.style.cssText = fadeVars(!!this.card._hass?.themes?.darkMode);
    const sc = root.querySelector(".scroller");
    // scrollLeft is 0 at the right end ("now" and the prediction) and negative going back
    const prev = this._view, atEnd = !prev || sc.scrollLeft >= -4;
    const rightT = prev ? prev.b + sc.scrollLeft / prev.pxPerS : null;
    root.querySelector(".labels").style.width = `${this.card.constructor.labelW || 0}px`;
    const view = this.card._dialogView(sc.clientWidth || NORMAL_W);
    if (!view) return;
    this._view = view;
    root.querySelector(".crumb").textContent = view.crumb || "";
    root.querySelector(".title").textContent = view.title || "";
    root.querySelector(".chip-slot").innerHTML = view.chip || "";
    root.querySelector(".info-slot").innerHTML = view.info;
    root.querySelector(".labels").innerHTML = view.labels || "";
    root.querySelector(".controls-slot").innerHTML = view.controls || "";
    sc.innerHTML = view.plot;
    const w = root.querySelector('[data-act="wide"]');
    w.innerHTML = htmlIcon(this.wide ? MDI.arrowCollapse : MDI.arrowExpand);
    w.setAttribute("aria-label", this.wide ? "Exit wide view" : "Wide view");
    w.title = w.getAttribute("aria-label");
    root.querySelector('[data-act="settings"]').hidden = !this._deviceId();
    sc.style.paddingBottom = `${Math.max(2, 14 - (sc.offsetHeight - sc.clientHeight))}px`; // less a classic scrollbar's height
    // Only move the view when its right end changed (time moved on): setting scrollLeft stops a scroll in progress.
    const want = reset || atEnd || rightT == null ? 0 : (rightT - view.b) * view.pxPerS;
    if (Math.abs(sc.scrollLeft - want) > 0.5) sc.scrollLeft = want;
    this._nearStart();
  }

  // Within a screen of the oldest time loaded: load the day before.
  _nearStart() {
    const sc = this.shadowRoot.querySelector(".scroller");
    if (sc.clientWidth && sc.scrollWidth - sc.clientWidth + sc.scrollLeft < sc.clientWidth) this.card._loadOlder();
  }

  _deviceId() {
    return this.card._hass?.entities?.[this.card._config?.entity]?.device_id;
  }

  // The device's page, as more-info's settings button.
  _settings() {
    const id = this._deviceId();
    this._dlg.close();
    if (!id) return;
    history.pushState(null, "", `/config/devices/device/${id}`);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  _closed() {
    hideTip(this._dlg);
    clearTimeout(this._tipTimer);
    this.remove();
    this.onClosed?.();
  }
}

// ===================================================================================== targets card
// One room's comfort band with cooler / warmer nudges: a tile card with flat buttons. Tap the nudge to go back to the schedule.
// It reads the room's comfort target, so it follows state changes straight away.
const TARGETS_TAG = "ac-optimiser-targets-card";
const TILE_CSS = `
  .tile { display: flex; align-items: center; gap: 10px; padding: 10px; cursor: pointer; }
  .ticon { width: 36px; height: 36px; border-radius: 50%; flex: none; display: grid; place-items: center;
    color: var(--c); background: color-mix(in srgb, var(--c) 20%, transparent); }
  .tinfo { min-width: 0; flex: 1; }
  .tname { font-size: 14px; font-weight: 500; line-height: 20px; letter-spacing: .1px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tstate { font-size: 12px; line-height: 16px; letter-spacing: .4px; color: var(--primary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  ha-card.targets { cursor: default; }
  .tleft { align-self: flex-start; font-size: 12px; line-height: 16px; color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
  .tctl { display: flex; justify-content: center; padding: 0 10px 8px; }
  .tctl .fctl { margin: 0; }
  .tctl .goal { font-size: 16px; color: var(--primary-text-color); min-width: 128px; margin: 0 4px; }
`;
class TargetsCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  static getStubConfig(hass) {
    return { entity: findEntity(hass, "comfort_target") || "" };
  }

  static getConfigForm() {
    const form = configForm("Any of the room's AC Optimiser entities", 6, 3);
    form.schema = form.schema.slice(0, 2);
    return form;
  }

  setConfig(config) {
    if (!config || typeof config.entity !== "string" || !config.entity.includes(".")) {
      throw new Error("Choose one of a room's AC Optimiser entities (entity: sensor.…)");
    }
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const ids = deviceEntities(hass, this._config?.entity);
    const key = `${watched(hass, [ids.comfort_target])}|${!!hass.themes?.darkMode}`;
    if (key !== this._key) {
      this._key = key;
      this._render();
    }
  }

  getCardSize() {
    return 2;
  }

  getGridOptions() {
    return { columns: 6, min_columns: 4, rows: 2, min_rows: 2 };
  }

  connectedCallback() {
    this._render(); // restarts the minute timer
  }

  disconnectedCallback() {
    clearTimeout(this._timer);
  }

  _render() {
    const hass = this._hass, cfg = this._config;
    if (!hass || !cfg) return;
    const root = this.shadowRoot;
    if (!root.querySelector("ha-card")) {
      root.innerHTML = `<style>${CSS}${TILE_CSS}</style><ha-card class="targets"></ha-card>`;
      const card = root.querySelector("ha-card");
      card.addEventListener("pointermove", (e) => {
        if (e.pointerType === "mouse") showTip(e);
      });
      card.addEventListener("pointerleave", () => hideTip());
      card.addEventListener("click", (e) => {
        if (act(this._hass, e)) return;
        // The header opens HA's more-info for the comfort target, as a tile card does.
        if (e.composedPath().some((n) => n.classList?.contains("tile"))) {
          const id = deviceEntities(this._hass, this._config.entity).comfort_target;
          if (id) this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: id }, bubbles: true, composed: true }));
        }
      });
    }
    const card = root.querySelector("ha-card");
    const ids = deviceEntities(hass, cfg.entity), st = hass.states[ids.comfort_target];
    const dev = hass.devices?.[hass.entities?.[cfg.entity]?.device_id];
    const name = cfg.name || (dev?.name_by_user || dev?.name || "").replace(/^AC Optimiser\s*/, "") || "Comfort";
    if (!st) {
      card.innerHTML = `<div class="tile"><div class="tinfo"><div class="tname">${esc(name)}</div></div></div><div class="warn">Choose one of a room's AC Optimiser entities.</div>`;
      return;
    }
    const shift = nudgeShift(st), unit = hass.config?.unit_system?.temperature || "°C";
    const c = shift > 0 ? COL.heat : shift < 0 ? COL.cool : "var(--state-icon-color)";
    const state = `Target ${num(Number(st.state))} ${unit}`;
    // Time left until the band is back on the schedule (the last nudge to end), as H:mm.
    const until = shift ? Math.max(...(st.attributes.nudges || []).map((n) => Date.parse(n.until)).filter((t) => t > 0)) : null;
    let left = "";
    if (until && isFinite(until)) {
      const m = Math.max(0, Math.ceil((until - Date.now()) / 60000));
      left = `<span class="tleft" data-tip="Back to the schedule at ${esc(clock(hass).label(until / 1000))}">${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}</span>`;
    }
    clearTimeout(this._timer);
    if (left) this._timer = setTimeout(() => this._render(), 60000 - (Date.now() % 60000) + 50);
    card.innerHTML = `<div class="tile"><span class="ticon" style="--c:${c}">${htmlIcon(MDI.homeThermometer, "currentColor", 24)}</span>
      <div class="tinfo"><div class="tname">${esc(name)}</div><div class="tstate">${esc(state)}</div></div>${left}</div>
      <div class="tctl">${flatTargets(hass, cfg.entity) || ""}</div>`;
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
if (!customElements.get(DIALOG_TAG)) customElements.define(DIALOG_TAG, StatusDialog);
if (!customElements.get(TARGETS_TAG)) {
  customElements.define(TARGETS_TAG, TargetsCard);
  window.customCards.push({
    type: TARGETS_TAG,
    name: "AC Optimiser targets",
    description: "A room's comfort band, with buttons to nudge it cooler or warmer for a while and to go back to the schedule.",
    preview: true,
    documentationURL: "https://github.com/othrayte/ha-ac-optimiser#targets-card",
    getEntitySuggestion: suggest(TARGETS_TAG, "comfort_target"),
  });
}
