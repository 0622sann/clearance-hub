import { api, session as store, ApiError } from "./api.js";
import { el, icon, toast, formatDate, formatDateTime, todayIso, daysBetween } from "./dom.js";
import { OFFICE_LABEL, officeCard, statusBanner, profileHeader, emptyState } from "./ui.js";

function skeleton() {
  return el("div", { class: "page" },
    el("p", { class: "sr-only", text: "Loading your clearance…" }),
    el("div", { class: "skeleton s-profile" }),
    el("div", { class: "skeleton s-banner" }),
    el("div", { class: "grid-2" }, el("div", { class: "skeleton s-card" }), el("div", { class: "skeleton s-card" })));
}

function deadlineCard(result, index) {
  const card = el("section", { class: "card rise", style: `--i:${index}` },
    el("h3", { class: "card-title" }, icon("calendar", 20), "Clearance deadline"));
  if (result.status !== "fulfilled" || !result.value || !result.value.deadline) {
    card.append(el("p", { class: "muted", text: "The deadline cannot be shown right now." }));
    return card;
  }
  const d = result.value;
  const left = daysBetween(todayIso(), d.deadline);
  const [tone, label] = left < 0 ? ["late", "Deadline passed"]
    : left === 0 ? ["soon", "Due today"]
    : left === 1 ? ["soon", "1 day left"]
    : [left <= 3 ? "soon" : "ok", `${left} days left`];
  const holidays = d.holidays_skipped ?? [];
  const skipped = holidays.length ? ` Skipped: ${holidays.map((day) => formatDate(day, true)).join(", ")}.` : "";
  const saved = d.source === "cache" ? " (Holiday list from the saved copy.)" : "";
  card.append(
    el("p", { class: "deadline-date", text: formatDate(d.deadline) }),
    el("span", { class: `pill ${tone}` }, icon("clock", 14), el("span", { text: label })),
    el("p", { class: "muted small",
              text: `${d.working_days} working days from ${formatDate(d.start_date)}, skipping weekends and holidays.${skipped}${saved}` }));
  return card;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast("Slip text copied.", "ok", 3000);
  } catch {
    toast("Could not copy. Select the text and copy it by hand.", "error");
  }
}

function slipCard(status, index, stillMine) {
  const card = el("section", { class: "card rise", style: `--i:${index}` },
    el("h3", { class: "card-title" }, icon("qr", 20), "Clearance slip"));

  if (status.overall !== "CLEARED") {
    const waiting = (status.offices ?? []).filter((o) => o.status !== "CLEARED").map((o) => OFFICE_LABEL[o.office] || o.office);
    card.append(el("div", { class: "slip-locked" },
      el("span", { class: "icon-wrap" }, icon("lock", 28)),
      el("p", { text: "Your clearance slip appears here once every office has cleared you." }),
      ...(waiting.length ? [el("p", { class: "muted small", text: `Still waiting on: ${waiting.join(", ")}.` })] : [])));
    return card;
  }

  const output = el("div", { class: "qr" });
  const label = el("span", { text: "Show my clearance slip" });
  const button = el("button", { type: "button", class: "btn block" }, icon("qr", 18), label);
  let shown = false;
  button.addEventListener("click", async () => {
    if (shown) {
      output.replaceChildren();
      label.textContent = "Show my clearance slip";
      shown = false;
      return;
    }
    button.disabled = true;
    try {
      const slip = await api.mySlip();
      if (!stillMine()) return;
      output.replaceChildren(
        el("img", { src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(slip.qr_svg)}`,
                    alt: "QR code of your clearance slip", width: "240", height: "240" }),
        el("p", { class: "hint-line" },
          el("span", { class: "pill ok" }, icon("clock", 14), el("span", { text: `Valid until ${formatDateTime(slip.expires_at)}` }))),
        el("p", { class: "muted small center", text: "Show this to the office. It stops working if a hold is placed on you." }),
        el("code", { class: "token", text: slip.token }),
        el("div", { class: "btn-row center" },
          el("button", { type: "button", class: "btn ghost", onclick: () => copyText(slip.token) }, icon("copy", 18), "Copy text")));
      label.textContent = "Hide slip";
      shown = true;
    } catch (error) {
      if (stillMine()) output.replaceChildren(el("p", { class: "alert" }, icon("alert", 16), el("span", { text: error.message })));
    } finally {
      button.disabled = false;
    }
  });
  card.append(button, output);
  return card;
}

function failure(root, current, message) {
  root.replaceChildren(el("div", { class: "page" },
    el("div", { class: "card rise" },
      emptyState("alert", "We could not load your clearance", message, "error"),
      el("div", { class: "btn-row center" },
        el("button", { type: "button", class: "btn", onclick: () => renderStudent(root, current) }, icon("refresh", 18), "Try again")))));
}

export async function renderStudent(root, current) {
  const stillMine = () => (store.get() || {}).token === current.token;
  root.setAttribute("aria-busy", "true");
  root.replaceChildren(skeleton());
  const [statusResult, deadlineResult] = await Promise.allSettled([api.myStatus(), api.deadline()]);
  if (!stillMine()) return;                       // logged out (or expired) while loading
  root.removeAttribute("aria-busy");
  if (statusResult.status !== "fulfilled") {
    const reason = statusResult.reason;
    failure(root, current, reason instanceof ApiError ? reason.message : "Something went wrong. Please try again.");
    return;
  }
  try {
    const status = statusResult.value;
    const refresh = el("button", { type: "button", class: "btn ghost", "aria-label": "Refresh my clearance" },
      icon("refresh", 18), el("span", { text: "Refresh" }));
    refresh.addEventListener("click", () => {
      refresh.classList.add("spinning");
      renderStudent(root, current);
    });
    root.replaceChildren(el("div", { class: "page" },
      el("div", { class: "card rise" },
        profileHeader(status, refresh),
        statusBanner(status, { self: true })),
      el("div", { class: "grid-2" },
        el("section", { class: "card rise", style: "--i:1" },
          el("h3", { class: "card-title" }, icon("building", 20), "Office clearances"),
          el("ul", { class: "office-grid list" }, ...(status.offices ?? []).map((office, i) => officeCard(office, { index: i })))),
        el("div", { class: "stack" },
          deadlineCard(deadlineResult, 2),
          slipCard(status, 3, stillMine)))));
  } catch {
    failure(root, current, "The clearance data came back in an unexpected shape. Please try again.");
  }
}