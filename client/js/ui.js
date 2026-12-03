// Pieces shared by the student page and the staff pages.
import { el, icon, initials, formatDateTime } from "./dom.js";

export const OFFICE_LABEL = { REGISTRAR: "Registrar", LIBRARY: "Library", ACCOUNTING: "Accounting / Cashier" };
export const OFFICE_ICON = { REGISTRAR: "building", LIBRARY: "book", ACCOUNTING: "wallet" };

export function badge(status) {
  const cleared = status === "CLEARED";
  return el("span", { class: `badge ${cleared ? "cleared" : "hold"}` },
    icon(cleared ? "check" : "x", 14),
    el("span", { text: cleared ? "CLEARED" : "HOLD" }));
}

export function chip(iconName, text) {
  return el("span", { class: "chip" }, icon(iconName, 14), el("span", { text }));
}

export function pageTitle(title, subtitle, iconName) {
  return el("header", { class: "page-title rise" },
    el("span", { class: "title-icon" }, icon(iconName, 26)),
    el("div", {}, el("h2", { text: title }), el("p", { class: "muted", text: subtitle })));
}

export function emptyState(iconName, title, text, kind = "") {
  return el("div", { class: `empty ${kind}`.trim() },
    el("span", { class: "icon-wrap" }, icon(iconName, 30)),
    el("strong", { text: title }),
    ...(text ? [el("p", { text })] : []));
}

// One office: icon, name, status badge, and the reason or decision details when there are any.
export function officeCard(office, { mine = false, index = 0 } = {}) {
  const cleared = office.status === "CLEARED";
  const head = [el("span", { class: "office-name", text: OFFICE_LABEL[office.office] || office.office })];
  if (mine) head.push(el("span", { class: "tag", text: "Your office" }));
  const body = [el("div", { class: "office-head" }, ...head), badge(office.status)];
  if (office.reason) body.push(el("p", { class: "office-reason", text: office.reason }));
  if (office.by) {
    body.push(el("p", { class: "office-meta" }, icon("clock", 14),
      el("span", { text: `Staff decision by ${office.by}, ${formatDateTime(office.at)}` })));
  }
  return el("li", { class: `office-card ${cleared ? "cleared" : "hold"}`, style: `--i:${index}` },
    el("span", { class: "office-icon" }, icon(OFFICE_ICON[office.office] || "building", 22)),
    el("div", { class: "office-body" }, ...body));
}

// The big overall result with a progress bar of how many offices have cleared.
export function statusBanner(status, { self = false } = {}) {
  const offices = status.offices ?? [];
  const done = offices.filter((o) => o.status === "CLEARED").length;
  const total = offices.length;
  const cleared = status.overall === "CLEARED";
  const who = self ? "you" : "this student";
  return el("div", { class: `banner ${cleared ? "cleared" : "hold"}`, role: "status" },
    el("span", { class: "banner-icon" }, icon(cleared ? "shield" : "alert", 28)),
    el("div", { class: "banner-text" },
      el("strong", { text: cleared ? "CLEARED" : "HOLD" }),
      el("span", { text: cleared ? `Every office has cleared ${who}.` : `Some offices still need to clear ${who}.` })),
    el("div", { class: "banner-progress" },
      el("div", { class: "progress", role: "progressbar", "aria-label": "Offices cleared",
                  "aria-valuemin": "0", "aria-valuemax": String(total), "aria-valuenow": String(done) },
        el("span", { style: `--p:${total ? (done / total) * 100 : 0}%` })),
      el("p", { class: "progress-label", text: `${done} of ${total} offices cleared` })));
}

export function profileHeader(status, ...actions) {
  return el("div", { class: "profile" },
    el("span", { class: "avatar lg", "aria-hidden": "true", text: initials(status.name) }),
    el("div", { class: "profile-main" },
      el("h2", { text: status.name }),
      el("div", { class: "chips" },
        chip("idcard", status.student_id),
        chip("cap", status.program_code),
        chip("calendar", `Year ${status.year_level ?? "?"}`))),
    el("div", { class: "profile-actions" }, ...actions));
}
