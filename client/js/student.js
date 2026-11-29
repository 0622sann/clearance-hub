import { api, session as store } from "./api.js";
import { el, formatDate, formatDateTime } from "./dom.js";

const OFFICE_LABEL = { REGISTRAR: "Registrar", LIBRARY: "Library", ACCOUNTING: "Accounting / Cashier" };

function badge(status) {
  const cleared = status === "CLEARED";
  return el("span", { class: `badge ${cleared ? "cleared" : "hold"}`, text: cleared ? "✓ CLEARED" : "✕ HOLD" });
}

export function officeRow(office) {
  const parts = [el("span", { class: "office-name", text: OFFICE_LABEL[office.office] || office.office }), badge(office.status)];
  if (office.reason) parts.push(el("span", { class: "reason", text: office.reason }));
  if (office.by) parts.push(el("span", { class: "reason", text: `Staff decision by ${office.by}, ${formatDateTime(office.at)}` }));
  return el("li", { class: "office" }, ...parts);
}

export function overallBanner(status) {
  const cleared = status.overall === "CLEARED";
  return el("div", { class: `overall ${cleared ? "cleared" : "hold"}`, role: "status" },
    el("strong", { text: cleared ? "✓ CLEARED" : "✕ HOLD" }),
    el("span", { text: cleared ? "Every office has cleared you." : "Some offices still need to clear you." }));
}

function deadlineBlock(result) {
  if (result.status !== "fulfilled") {
    return el("p", { class: "hint", text: "The deadline cannot be shown right now." });
  }
  const d = result.value;
  const skipped = d.holidays_skipped.length
    ? ` Skipped: ${d.holidays_skipped.map((day) => formatDate(day, true)).join(", ")}.` : "";
  const saved = d.source === "cache" ? " (Holiday list from the saved copy.)" : "";
  return el("div", {},
    el("p", {}, el("strong", { text: formatDate(d.deadline) })),
    el("p", { class: "hint",
              text: `${d.working_days} working days from ${formatDate(d.start_date)}, skipping weekends and holidays.${skipped}${saved}` }));
}

function slipBlock(status) {
  const box = el("div", { class: "qr" });
  if (status.overall !== "CLEARED") {
    box.append(el("p", { class: "hint", text: "Your clearance slip appears here once every office has cleared you." }));
    return box;
  }
  const output = el("div");
  const button = el("button", { type: "button", text: "Show my clearance slip" });
  let shown = false;
  button.addEventListener("click", async () => {
    if (shown) {
      output.replaceChildren();
      button.textContent = "Show my clearance slip";
      shown = false;
      return;
    }
    button.disabled = true;
    try {
      const slip = await api.mySlip();
      output.replaceChildren(
        el("img", { src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(slip.qr_svg)}`,
                    alt: "QR code of your clearance slip" }),
        el("p", { class: "hint",
                  text: `Valid until ${formatDateTime(slip.expires_at)}. Show this to the office. It stops working if a hold is placed on you.` }),
        el("code", { class: "token", text: slip.token }));
      button.textContent = "Hide slip";
      shown = true;
    } catch (error) {
      output.replaceChildren(el("p", { class: "notice error", text: error.message }));
    } finally {
      button.disabled = false;
    }
  });
  box.append(button, output);
  return box;
}

export async function renderStudent(root, current) {
  const stillMine = () => (store.get() || {}).token === current.token;
  root.replaceChildren(el("p", { class: "hint", text: "Loading your clearance…" }));
  const [statusResult, deadlineResult] = await Promise.allSettled([api.myStatus(), api.deadline()]);
  if (!stillMine()) return;                       // logged out (or expired) while loading
  if (statusResult.status !== "fulfilled") {
    root.replaceChildren(
      el("h2", { text: "Your clearance" }),
      el("p", { class: "notice error", text: statusResult.reason.message }),
      el("button", { type: "button", text: "Try again", onclick: () => renderStudent(root, current) }));
    return;
  }
  const status = statusResult.value;
  root.replaceChildren(
    el("h2", { text: status.name }),
    el("p", { class: "hint", text: `${status.student_id} · ${status.program_code} · Year ${status.year_level ?? "?"}` }),
    overallBanner(status),
    el("ul", { class: "offices" }, ...status.offices.map(officeRow)),
    el("h3", { text: "Clearance deadline" }),
    deadlineBlock(deadlineResult),
    el("h3", { text: "Clearance slip" }),
    slipBlock(status),
    el("p", {}, el("button", { type: "button", class: "secondary", text: "Refresh", onclick: () => renderStudent(root, current) })));
}