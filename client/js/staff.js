import { api, session as store } from "./api.js";
import { el, icon, toast, formatDate, formatDateTime, todayIso, greeting } from "./dom.js";
import { officeCard, statusBanner, profileHeader, pageTitle, emptyState } from "./ui.js";

const STUDENT_ID = /^\d{4}-\d{5}$/;
const VERDICTS = {
  ok: "Genuine slip, and the student is cleared right now.",
  malformed: "This is not a clearance slip.",
  bad_signature: "Forged or altered slip. Do not accept it.",
  expired: "This slip has expired.",
  no_longer_cleared: "The student is no longer cleared.",
  unknown_student: "The Registrar no longer lists this student.",
};


const PAGES = {
  REGISTRAR: {
    title: "Registrar",
    icon: "building",
    intro: "Check student clearances, verify slips and download reports.",
    decides: null,
    report: true,
    can: ["Look up any student's clearance", "Verify a clearance slip", "Download the Registrar report"],
    limits: "Holds and sign-offs belong to the Library and Accounting.",
  },
  LIBRARY: {
    title: "Library",
    icon: "book",
    intro: "Look up a student, then place a hold or sign off the Library.",
    decides: "LIBRARY",
    report: false,
    can: ["Search by student ID", "Place a hold with a reason", "Sign off when cleared", "Verify slips"],
    limits: "You cannot change any other office.",
  },
  ACCOUNTING: {
    title: "Accounting / Cashier",
    icon: "wallet",
    intro: "Look up a student, then place a hold or sign off the Accounting / Cashier.",
    decides: "ACCOUNTING",
    report: false,
    can: ["Search by student ID", "Place a hold with a reason", "Sign off when cleared", "Verify slips"],
    limits: "You cannot change any other office.",
  },
};

const hasPage = (office) => typeof office === "string" && Object.hasOwn(PAGES, office);

// The navigation links for an account. An account with no office gets none.
export function staffTabs(office) {
  if (!hasPage(office)) return [];
  const tabs = [{ tab: "home", label: "Home", icon: "home" }, { tab: "verify", label: "Verify slip", icon: "qr" }];
  if (PAGES[office].report) tabs.push({ tab: "reports", label: "Reports", icon: "file" });
  return tabs;
}

// The last student a staff member looked up, so switching pages does not lose it.
let memory = { token: null, status: null };

function field(id, label, control) {
  return el("div", {}, el("label", { for: id, text: label }), control);
}

function spinnerButton(className, iconName, text) {
  return el("button", { type: "submit", class: className },
    el("span", { class: "spinner", "aria-hidden": "true" }), icon(iconName, 18), el("span", { class: "label", text }));
}

function orbs() {
  return el("div", { class: "hero-deco", "aria-hidden": "true" },
    el("span", { class: "orb o1" }), el("span", { class: "orb o2" }), el("span", { class: "orb o3" }));
}

// ---------------------------------------------------------------- home: welcome, search, results

// Whole days from today to a "YYYY-MM-DD" date (negative if it has passed).
function daysUntil(isoDate) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const [ty, tm, td] = todayIso().split("-").map(Number);
  return Math.round((Date.UTC(y, m - 1, d) - Date.UTC(ty, tm - 1, td)) / 86400000);
}

function shortDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-PH", { month: "short", day: "numeric" });
}

// "Deadline: Dec 1 · Closed 3 days ago", filled in when the server answers.
function deadlineLine(stillMine) {
  const line = el("p", { class: "deadline-line", text: "Deadline: …" });
  api.deadline().then((info) => {
    if (!stillMine()) return;
    const days = daysUntil(info.deadline);
    const [text, tone] =
      days < 0 ? [`Closed ${-days} day${-days === 1 ? "" : "s"} ago`, "late"]
      : days === 0 ? ["Due today", "soon"]
      : days <= 3 ? [`${days} day${days === 1 ? "" : "s"} left`, "soon"]
      : [`${days} days left`, "ok"];
    line.className = `deadline-line ${tone}`;
    line.replaceChildren(icon("info", 18), el("span", { text: `Deadline: ${shortDate(info.deadline)} · ${text}` }));
  }).catch(() => { if (stillMine()) line.remove(); });
  return line;
}

// Registrar only: three numbers, no wrapping card.
function statsRow(stillMine) {
  const row = el("div", { class: "stats rise", style: "--i:2" },
    el("div", { class: "skeleton s-stat" }), el("div", { class: "skeleton s-stat" }), el("div", { class: "skeleton s-stat" }));
  api.report("json").then(async ({ blob }) => {
    const data = JSON.parse(await blob.text());
    if (!stillMine()) return;
    const total = data.rows.length;
    const cleared = data.rows.filter((r) => r.overall === "CLEARED").length;
    const stat = (value, label, tone) =>
      el("div", { class: `stat ${tone}` }, el("strong", { text: String(value) }), el("span", { text: label }));
    row.replaceChildren(stat(total, "Students", ""), stat(cleared, "Fully cleared", "ok"), stat(total - cleared, "On hold", "bad"));
  }).catch(() => { if (stillMine()) row.remove(); });
  return row;
}


function deadlineTile(stillMine) {
  const heading = () => [
    el("span", { class: "tile-icon" }, icon("info", 22)),
    el("h3", { text: "Clearance deadline" })];
  const tile = el("div", { class: "tile rise", style: "--i:1" },
    ...heading(), el("p", { class: "muted", text: "Loading…" }));
  api.deadline().then((info) => {
    if (!stillMine()) return;
    const days = daysUntil(info.deadline);
    const [text, tone] =
      days < 0 ? [`Closed ${-days} day${-days === 1 ? "" : "s"} ago`, "late"]
      : days === 0 ? ["Due today", "soon"]
      : days <= 3 ? [`${days} day${days === 1 ? "" : "s"} left`, "soon"]
      : [`${days} days left`, "ok"];
    tile.replaceChildren(...heading(),
      el("p", { class: "deadline-date", text: formatDate(info.deadline) }),
      el("span", { class: `pill ${tone}`, text }));
  }).catch(() => { if (stillMine()) tile.remove(); });
  return tile;
}

function officeTiles(page, stillMine) {
  return el("div", { class: "tiles" },
    deadlineTile(stillMine),
    el("div", { class: "tile rise", style: "--i:2" },
      el("span", { class: "tile-icon" }, icon("user", 22)),
      el("h3", { text: "What you can do" }),
      el("ul", {}, ...page.can.map((text) => el("li", { text })))),
    el("div", { class: "tile rise", style: "--i:3" },
      el("span", { class: "tile-icon" }, icon("shield", 22)),
      el("h3", { text: "How it works" }),
      el("ul", {},
        el("li", { text: page.limits }),
        el("li", { text: "A hold stays until staff sign off that office." }),
        el("li", { text: "A sign-off only counts if it is newer than the latest import." }))));
}


function infoTiles(page, stillMine) {
  // Library and Accounting: just the deadline pill.
  if (!page.report) return officeTiles(page, stillMine);
  return el("div", { class: "stack" },
    el("div", { class: "glance-head rise", style: "--i:1" },
      el("h3", { class: "section-title", text: "Clearance at a glance" }), deadlineLine(stillMine)),
    statsRow(stillMine));
}

function homeView(page, current, stillMine) {
  const result = el("div", { class: "result", "aria-live": "polite" });
  let latest = 0;                                  // only the newest search may paint

  const input = el("input", { id: "lookup-id", name: "student_id", inputmode: "numeric", autocomplete: "off",
                              maxlength: "10", placeholder: "Student ID", "aria-describedby": "lookup-hint" });
  input.addEventListener("input", () => {          // 202612345 -> 2026-12345 while typing
    const digits = input.value.replace(/\D/g, "").slice(0, 9);
    input.value = digits.length > 4 ? `${digits.slice(0, 4)}-${digits.slice(4)}` : digits;
  });
  const searchButton = spinnerButton("btn gold", "search", "Search");
  const form = el("form", { id: "lookup-form", class: "search", role: "search" },
    el("label", { for: "lookup-id", class: "sr-only", text: "Student ID" }),
    el("div", { class: "field" }, el("span", { class: "field-icon" }, icon("idcard", 20)), input),
    searchButton);

  const hero = el("section", { class: "hero rise", "aria-labelledby": "welcome-title" },
    orbs(),
    el("div", { class: "hero-top" },
      el("span", { class: "hero-icon" }, icon(page.icon, 28)),
      el("div", {},
        el("p", { class: "eyebrow", text: `${greeting()} · ${formatDate(todayIso())}` }),
        el("h2", { id: "welcome-title", text: `Welcome to the ${page.title} desk` }))),
    el("p", { class: "hero-intro", text: page.intro }),
    form,
    el("p", { id: "lookup-hint", class: "search-hint", text: "Example: 2026-12345" }));

 function showTiles() {
  memory = { token: current.token, status: null };
  input.value = "";
  result.replaceChildren(infoTiles(page, stillMine));
}

  function setLoading(on) {
    searchButton.disabled = on;
    searchButton.classList.toggle("loading", on);
  }


  function backButton() {
  const back = el("button", { type: "button", class: "btn ghost" },
    icon("home", 18), el("span", { text: "Back" }));
  back.addEventListener("click", () => {
    showTiles();                                   // restores the numbers and the deadline
    window.scrollTo({ top: 0, behavior: "smooth" });
    input.focus();
  });
  return el("div", { class: "back-row" }, back);
}

  function showStudent(status) {
    memory = { token: current.token, status };
    const actions = [];
    const dialogs = [];
    if (page.decides) {
      const { holdDialog, signDialog } = decisionDialogs(status);
      const holdButton = el("button", { type: "button", class: "btn danger" }, icon("ban", 18), el("span", { text: "Place hold" }));
      holdButton.addEventListener("click", () => openDialog(holdDialog));
      const signButton = el("button", { type: "button", class: "btn" }, icon("check", 18), el("span", { text: "Sign off" }));
      signButton.addEventListener("click", () => openDialog(signDialog));
      actions.push(holdButton, signButton);
      dialogs.push(holdDialog, signDialog);
    }
    const offices = status.offices ?? [];
    const parts = [
      backButton(),
      el("div", { class: "card rise" },
        profileHeader(status, ...actions),
        statusBanner(status)),
      el("ul", { class: "office-grid list" },
        ...offices.map((office, i) => officeCard(office, { index: i, mine: office.office === page.decides })))];
    if (!page.decides) {
      parts.push(el("div", { class: "note card rise", style: "--i:3" }, icon("info", 20), el("p", { text: page.limits })));
    }
    result.replaceChildren(...parts, ...dialogs);
  }

  async function lookup(id) {
    if (!STUDENT_ID.test(id)) {
      result.replaceChildren(
        backButton(),
        emptyState("alert", "Check the student ID", "Enter a student ID like 2026-12345.", "error"));
      input.focus();
      return;
    }
    const mine = ++latest;
    setLoading(true);
    result.replaceChildren(el("div", { class: "stack" },
      el("p", { class: "sr-only", text: "Searching…" }),
      el("div", { class: "skeleton s-profile" }), el("div", { class: "skeleton s-banner" })));
    try {
      const status = await api.studentStatus(id);
      if (mine === latest && stillMine()) showStudent(status);
    } catch (error) {
      if (mine === latest && stillMine()) {
        result.replaceChildren(
          backButton(),
          emptyState("search", error.status === 404 ? "Student not found" : "Search failed", error.message, "error"));
      }
    } finally {
      if (mine === latest) setLoading(false);
    }
  }

  function openDialog(dialog) {
    dialog.showModal();
    const first = dialog.querySelector("input");
    if (first) first.focus();
  }

  // A modal window with a form inside. Errors show inside the window, because a toast would sit behind it.
  function buildModal(status, { id, tone, iconName, title, intro, submitLabel, submitClass, fields, validate, run, success }) {
    const alert = el("p", { class: "alert", role: "alert", hidden: "" });
    const submit = spinnerButton(`btn ${submitClass}`, iconName, submitLabel);
    const cancel = el("button", { type: "button", class: "btn ghost", text: "Cancel" });
    const close = el("button", { type: "button", class: "icon-btn", "aria-label": "Close" }, icon("x", 20));
    const modalForm = el("form", { novalidate: "" }, ...fields, alert,
      el("div", { class: "modal-actions" }, cancel, submit));
    const dialog = el("dialog", { class: `modal ${tone}`, "aria-labelledby": `${id}-title` },
      el("div", { class: "modal-body" },
        el("div", { class: "modal-head" },
          el("span", { class: "modal-icon" }, icon(iconName, 22)),
          el("h3", { id: `${id}-title`, text: title }),
          close),
        el("p", { class: "modal-student", text: `${status.name} · ${status.student_id}` }),
        el("p", { class: "muted small", text: intro }),
        modalForm));

    const showAlert = (text) => {
      alert.replaceChildren(icon("alert", 16), el("span", { text }));
      alert.hidden = false;
    };
    const setBusy = (on) => {
      [submit, cancel, close].forEach((button) => { button.disabled = on; });
      submit.classList.toggle("loading", on);
    };
    cancel.addEventListener("click", () => dialog.close());
    close.addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => { alert.hidden = true; });
    modalForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      alert.hidden = true;
      const problem = validate();
      if (problem) {
        showAlert(problem);
        return;
      }
      setBusy(true);
      try {
        const done = await run();
        if (!stillMine()) return;
        dialog.close();
        showStudent(done.status);
        toast(success, "ok");
      } catch (error) {
        if (!stillMine()) return;
        showAlert(error.message);
        setBusy(false);
      }
    });
    return dialog;
  }

  // The office is fixed by the page, so there is no list to choose from.
  function decisionDialogs(status) {
    const office = page.decides;

    const holdReason = el("input", { id: "hold-reason", name: "reason", maxlength: "200", autocomplete: "off",
                                     "aria-describedby": "hold-count" });
    const holdCount = el("p", { id: "hold-count", class: "counter", text: "0 / 200" });
    holdReason.addEventListener("input", () => { holdCount.textContent = `${holdReason.value.length} / 200`; });
    const holdDialog = buildModal(status, {
      id: "hold-modal", tone: "danger", iconName: "ban", title: "Place a hold",
      intro: "Blocks the student's clearance until your office signs off.",
      submitLabel: "Place hold", submitClass: "danger",
      fields: [field("hold-reason", `Reason for the ${page.title} hold`, holdReason), holdCount],
      validate: () => {
        if (holdReason.value.trim().length >= 3) return "";
        holdReason.focus();
        return "Please enter a reason of at least 3 characters.";
      },
      run: () => api.hold(status.student_id, office, holdReason.value.trim()),
      success: "Hold placed.",
    });

    const signNote = el("input", { id: "signoff-note", name: "note", maxlength: "200", autocomplete: "off" });
    const signDialog = buildModal(status, {
      id: "signoff-modal", tone: "success", iconName: "check", title: `Sign off ${page.title}`,
      intro: "Clears the student for your office. It only counts if it is newer than the latest import.",
      submitLabel: "Sign off", submitClass: "",
      fields: [field("signoff-note", "Note (optional)", signNote)],
      validate: () => "",
      run: () => api.signoff(status.student_id, office, signNote.value.trim()),
      success: "Signed off.",
    });
    return { holdDialog, signDialog };
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    lookup(input.value.trim());
  });

  if (memory.status) {
    input.value = memory.status.student_id;
    showStudent(memory.status);
  } else {
    showTiles();
  }
  return el("div", { class: "page" }, hero, result);
}

// ---------------------------------------------------------------- verify slip

function verdictBox(out) {
  const ok = out.valid;
  const rows = [];
  if (out.name) rows.push(["Student", out.name]);
  if (out.student_id) rows.push(["Student ID", out.student_id]);
  if (out.program_code) rows.push(["Program", out.program_code]);
  if (ok && out.expires_at) rows.push(["Valid until", formatDateTime(out.expires_at)]);
  return el("div", { class: "verdict-box" },
    el("div", { class: `verdict ${ok ? "valid" : "invalid"}` },
      el("span", { class: "verdict-icon" }, icon(ok ? "check" : "x", 30)),
      el("div", { class: "verdict-text" },
        el("strong", { class: "verdict-title", text: ok ? "VALID" : "NOT VALID" }),
        el("p", { class: "verdict-msg", text: VERDICTS[out.reason] || "" }))),
    ...(rows.length
      ? [el("dl", { class: "facts" }, ...rows.map(([label, value]) =>
          el("div", { class: "fact" }, el("dt", { text: label }), el("dd", { text: value }))))]
      : []));
}

function verifyView(page, current, stillMine) {
  const idle = () => emptyState("qr", "No slip checked yet", "The verdict will appear here.");
  const verdict = el("div", { class: "verdict-slot", role: "status", "aria-live": "polite" }, idle());
  const box = el("textarea", { id: "slip-text", name: "slip", rows: "6", spellcheck: "false",
                               autocomplete: "off", placeholder: "Paste the text of the slip here" });
  const verifyButton = spinnerButton("btn", "shield", "Verify slip");
  let latest = 0;

  const paste = el("button", { type: "button", class: "btn ghost" }, icon("clipboard", 18), el("span", { text: "Paste" }));
  paste.addEventListener("click", async () => {
    try {
      box.value = await navigator.clipboard.readText();
      box.focus();
    } catch {
      toast("Your browser blocked pasting. Click the box and press Ctrl+V instead.", "error");
    }
  });
  const clear = el("button", { type: "button", class: "btn ghost" }, icon("x", 18), el("span", { text: "Clear" }));
  clear.addEventListener("click", () => {
    latest += 1;
    box.value = "";
    verdict.replaceChildren(idle());
    verifyButton.disabled = false;
    verifyButton.classList.remove("loading");
    box.focus();
  });

  const form = el("form", { id: "verify-form" },
    field("slip-text", "Slip text", box),
    el("div", { class: "btn-row" }, verifyButton, paste, clear));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const token = box.value.replace(/\s+/g, "");
    if (token.length < 20 || token.length > 800) {
      verdict.replaceChildren(emptyState("alert", "Paste the full text of the slip", "", "error"));
      return;
    }
    const mine = ++latest;
    verifyButton.disabled = true;
    verifyButton.classList.add("loading");
    try {
      const out = await api.verifySlip(token);
      if (mine === latest && stillMine()) verdict.replaceChildren(verdictBox(out));
    } catch (error) {
      if (mine === latest && stillMine()) verdict.replaceChildren(emptyState("alert", "Could not verify", error.message, "error"));
    } finally {
      if (mine === latest) {
        verifyButton.disabled = false;
        verifyButton.classList.remove("loading");
      }
    }
  });

  return el("div", { class: "page" },
    pageTitle("Verify a clearance slip", "Check that a student's QR slip is genuine and still valid.", "qr"),
    el("div", { class: "grid-2 even" },
      el("section", { class: "card rise", style: "--i:1" },
        el("h3", { class: "card-title" }, icon("clipboard", 20), "Slip details"),
        el("ol", { class: "steps" },
          el("li", { text: "Ask the student to show their clearance slip." }),
          el("li", { text: "Copy the slip text and paste it below." }),
          el("li", { text: "Read the verdict. Only accept a slip marked VALID." })),
        form),
      el("section", { class: "card verdict-card rise", style: "--i:2" },
        el("h3", { class: "card-title" }, icon("shield", 20), "Verdict"),
        verdict)));
}

// ---------------------------------------------------------------- registrar report

function reportsView(page, current, stillMine) {
  async function download(format, button) {
    button.disabled = true;
    button.classList.add("loading");
    try {
      const { blob, filename } = await api.report(format);
      if (!stillMine()) return;
      const url = URL.createObjectURL(blob);
      const link = el("a", { href: url, download: filename });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast(`Downloaded ${filename}.`, "ok");
    } catch (error) {
      if (stillMine()) toast(error.message, "error");
    } finally {
      button.disabled = false;
      button.classList.remove("loading");
    }
  }

  function tile(id, format, title, text, secondary, index) {
    const button = el("button", { type: "button", id, class: secondary ? "btn ghost" : "btn" },
      el("span", { class: "spinner", "aria-hidden": "true" }), icon("download", 18), `Download ${format.toUpperCase()}`);
    button.addEventListener("click", () => download(format, button));
    return el("div", { class: "tile rise", style: `--i:${index}` },
      el("span", { class: "tile-icon" }, icon("file", 22)),
      el("h3", { text: title }), el("p", { text }), el("div", { class: "tile-action" }, button));
  }

  return el("div", { class: "page" },
    pageTitle("Registrar report", "One row per student, ready to download.", "file"),
    el("div", { class: "tiles" },
      tile("report-csv", "csv", "CSV file", "Opens in Excel or Google Sheets.", false, 1),
      tile("report-json", "json", "JSON file", "For other systems and scripts.", true, 2)),
    el("div", { class: "note card rise", style: "--i:3" },
      icon("lock", 20),
      el("p", { text: "Student IDs are masked, and there are no names, reasons or amounts in the report." })));
}

// ---------------------------------------------------------------- entry point

export function renderStaff(root, current, tab = "home") {
  if (!hasPage(current.office)) {
    // An account with no office has no page. Nothing is shown, and the server refuses its actions anyway.
    root.replaceChildren(el("div", { class: "page" }, el("div", { class: "card rise" },
      emptyState("lock", "No tools for this account",
        "This staff account has no office assigned, so it has no tools. Ask the system owner to set one.", "error"))));
    return;
  }
  const page = PAGES[current.office];
  const stillMine = () => (store.get() || {}).token === current.token;
  if (memory.token !== current.token) memory = { token: current.token, status: null };
  const allowed = staffTabs(current.office).map((item) => item.tab);
  const active = allowed.includes(tab) ? tab : "home";
  const build = { home: homeView, verify: verifyView, reports: reportsView }[active];
  root.replaceChildren(build(page, current, stillMine));
}