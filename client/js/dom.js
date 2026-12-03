const SVG_NS = "http:" + "//www.w3.org/2000/svg";

// Builds elements safely: strings are always added as TEXT, never as HTML.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "style" && typeof value === "string") {
      for (const decl of value.split(";")) {
        const [prop, val] = decl.split(":");
        if (prop && val) node.style.setProperty(prop.trim(), val.trim());
      }
    } else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}


// ---- icons: small inline SVGs, drawn with the current text colour ----
const svg = document.createElementNS(SVG_NS, "svg");
const ICONS = {
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3zM8.5 12l2.5 2.5 4.5-5",
  check: "M5 12.5l4.5 4.5L19 7.5",
  x: "M6 6l12 12M18 6L6 18",
  logout: "M9 4H5v16h4M16 8l4 4-4 4M20 12H9",
  user: "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4 20c0-4 3.5-6 8-6s8 2 8 6",
  lock: "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  "eye-off": "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM3 3l18 18",
  qr: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 14h2v6h-4M14 18v2",
  download: "M12 4v11M7 10l5 5 5-5M5 20h14",
  book: "M5 4h10a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3V4zM5 17a3 3 0 0 1 3-3h10",
  wallet: "M4 7h15a1 1 0 0 1 1 1v11H5a1 1 0 0 1-1-1V7zM4 7l12-3v3M15 13h3",
  building: "M4 20h16M6 20V9l6-5 6 5v11M10 20v-5h4v5",
  calendar: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
  clock: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4l3 2",
  alert: "M12 4l9 16H3L12 4zM12 10v4M12 17v.5",
  copy: "M9 9h11v11H9zM5 15V4h11",
  refresh: "M20 11a8 8 0 0 0-14-4M4 4v4h4M4 13a8 8 0 0 0 14 4M20 20v-4h-4",
  idcard: "M3 6h18v12H3zM7 11a1.500 1.500 0 1 0 0 .01M12 10h6M12 14h5",
  file: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
  info: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 11v5M12 8v.5",
  ban: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM6.500 6.500l11 11",
  clipboard: "M9 4h6v3H9zM7 5H5v15h14V5h-2M9 12h6M9 16h4",
  arrow: "M5 12h14M13 6l6 6-6 6",
  cap: "M2 9l10-5 10 5-10 5-10-5zM6 11.500V16c0 1.500 3 3 6 3s6-1.500 6-3v-4.500M22 9v6",
};

export function icon(name, size = 20) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("class", "icon");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", ICONS[name] || ICONS.info);
  svg.append(path);
  return svg;
}

// ---- toast: one message box that stays in the page so screen readers announce it ----
let toastTimer;
export function toast(text, kind = "info", ms = 6000) {
  const box = document.getElementById("notice");
  if (!box) return;
  clearTimeout(toastTimer);
  if (!text) {
    box.className = "toast";
    return;
  }
  const mark = kind === "error" ? "alert" : kind === "ok" ? "check" : "info";
  box.replaceChildren(icon(mark, 18), el("span", { text }));
  box.className = `toast ${kind} show`;
  toastTimer = setTimeout(() => box.classList.remove("show"), ms);
}

// ---- dates ----
// "2026-12-01" -> "Tuesday, December 1, 2026". Built from the parts so no time zone can shift the day.
export function formatDate(isoDate, short = false) {
  const [year, month, day] = isoDate.split("-").map(Number);
  const options = short
    ? { weekday: "short", month: "short", day: "numeric" }
    : { weekday: "long", year: "numeric", month: "long", day: "numeric" };
  return new Date(year, month - 1, day).toLocaleDateString("en-PH", options);
}

// "2026-11-27T06:00:50.088795+00:00" -> the viewer's local date and time.
export function formatDateTime(iso) {
  const when = new Date(String(iso).replace(/\.\d+/, ""));
  return Number.isNaN(when.getTime()) ? String(iso) : when.toLocaleString("en-PH", { dateStyle: "medium", timeStyle: "short" });
}

// Today as "YYYY-MM-DD" in the viewer's own calendar.
export function todayIso() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

// Whole days from one "YYYY-MM-DD" to another (negative when the second is earlier).
export function daysBetween(fromIso, toIso) {
  const [fy, fm, fd] = fromIso.split("-").map(Number);
  const [ty, tm, td] = toIso.split("-").map(Number);
  return Math.round((Date.UTC(ty, tm - 1, td) - Date.UTC(fy, fm - 1, fd)) / 86400000);
}

export function initials(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  const last = parts.length > 1 ? parts[parts.length - 1][0] : "";
  return (parts[0][0] + last).toUpperCase();
}

export function greeting() {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}