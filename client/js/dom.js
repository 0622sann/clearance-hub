// Builds elements safely: strings are always added as TEXT, never as HTML.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}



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