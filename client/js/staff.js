import { api, session as store } from "./api.js";
import { el, formatDateTime } from "./dom.js";
import { officeRow } from "./student.js";

const STUDENT_ID = /^\d{4}-\d{5}$/;
const VERDICTS = {
  ok: "Genuine slip, and the student is cleared right now.",
  malformed: "This is not a clearance slip.",
  bad_signature: "Forged or altered slip. Do not accept it.",
  expired: "This slip has expired.",
  no_longer_cleared: "The student is no longer cleared.",
  unknown_student: "The Registrar no longer lists this student.",
};

// One page per staff account. The account's office decides which tools its page shows.
// The server enforces the same rules, so a page that is edited in the browser still cannot do more.
const PAGES = {
  REGISTRAR: {
    title: "Registrar",
    intro: "Look up any student's clearance, check a clearance slip and download the Registrar report. " +
           "Holds and sign-offs belong to the Library and Accounting.",
    decides: null,
    report: true,
  },
  LIBRARY: {
    title: "Library",
    intro: "Look up a student, then place a hold or sign off the Library. You cannot change any other office.",
    decides: "LIBRARY",
    report: false,
  },
  ACCOUNTING: {
    title: "Accounting / Cashier",
    intro: "Look up a student, then place a hold or sign off the Accounting / Cashier. You cannot change any other office.",
    decides: "ACCOUNTING",
    report: false,
  },
};

function field(id, label, control) {
  return el("div", {}, el("label", { for: id, text: label }), control);
}

function staffBanner(status) {
  const cleared = status.overall === "CLEARED";
  return el("div", { class: `overall ${cleared ? "cleared" : "hold"}`, role: "status" },
    el("strong", { text: cleared ? "✓ CLEARED" : "✕ HOLD" }),
    el("span", { text: cleared ? "Every office has cleared this student." : "Some offices still need to clear this student." }));
}

function verdictBox(out) {
  const parts = [el("strong", { text: out.valid ? "✓ VALID" : "✕ NOT VALID" }),
                 el("span", { text: ` ${VERDICTS[out.reason] || ""}` })];
  if (out.name) {
    parts.push(el("div", { text: `${out.name} (${out.student_id}${out.program_code ? `, ${out.program_code}` : ""})` }));
  }
  if (out.valid) parts.push(el("div", { class: "hint", text: `Slip valid until ${formatDateTime(out.expires_at)}.` }));
  return el("div", { class: `verdict ${out.valid ? "valid" : "invalid"}` }, ...parts);
}

export function renderStaff(root, current) {
  const page = PAGES[current.office];
  if (!page) {
    // An account with no office has no page. Nothing is shown, and the server refuses its actions anyway.
    root.replaceChildren(el("h2", { text: "Staff tools" }),
      el("p", { class: "notice error", role: "status",
                text: "This staff account has no office assigned, so it has no tools. Ask the system owner to set one." }));
    return;
  }

  const stillMine = () => (store.get() || {}).token === current.token;
  const message = el("p", { class: "notice", role: "status", hidden: "" });
  const result = el("div");

  function say(text, kind = "info") {
    message.textContent = text;
    message.className = kind === "info" ? "notice" : `notice ${kind}`;
    message.hidden = !text;
  }

  function showStudent(status) {
    const parts = [
      el("h3", { text: status.name }),
      el("p", { class: "hint", text: `${status.student_id} · ${status.program_code} · Year ${status.year_level ?? "?"}` }),
      staffBanner(status),
      el("ul", { class: "offices" }, ...status.offices.map(officeRow))];
    if (page.decides) parts.push(decisionForms(status.student_id));
    result.replaceChildren(...parts);
  }

  async function lookup(id) {
    say("");
    if (!STUDENT_ID.test(id)) {
      say("Enter a student ID like 2026-12345.", "error");
      return;
    }
    try {
      const status = await api.studentStatus(id);
      if (stillMine()) showStudent(status);
    } catch (error) {
      if (!stillMine()) return;
      result.replaceChildren();
      say(error.message, "error");
    }
  }

  async function act(call, success, form) {
    const buttons = form.querySelectorAll("button");
    buttons.forEach((button) => { button.disabled = true; });
    try {
      const done = await call();
      if (!stillMine()) return;
      showStudent(done.status);
      say(success, "ok");
    } catch (error) {
      if (!stillMine()) return;
      say(error.message, "error");
      buttons.forEach((button) => { button.disabled = false; });
    }
  }

  // The office is fixed by the page, so there is no list to choose from.
  function decisionForms(studentId) {
    const office = page.decides;
    const holdReason = el("input", { id: "hold-reason", name: "reason", minlength: "3", maxlength: "200",
                                     required: "", autocomplete: "off" });
    const holdForm = el("form", { id: "hold-form" },
      field("hold-reason", `Reason for the ${page.title} hold`, holdReason),
      el("p", {}, el("button", { type: "submit", text: "Place hold" })));
    holdForm.addEventListener("submit", (event) => {
      event.preventDefault();
      act(() => api.hold(studentId, office, holdReason.value.trim()), "Hold placed.", holdForm);
    });

    const signNote = el("input", { id: "signoff-note", name: "note", maxlength: "200", autocomplete: "off" });
    const signForm = el("form", { id: "signoff-form" },
      field("signoff-note", "Note (optional)", signNote),
      el("p", {}, el("button", { type: "submit", class: "secondary", text: `Sign off ${page.title}` })));
    signForm.addEventListener("submit", (event) => {
      event.preventDefault();
      act(() => api.signoff(studentId, office, signNote.value.trim()), "Signed off.", signForm);
    });

    return el("div", { class: "actions" }, el("h3", { text: `${page.title} decisions` }), holdForm, signForm,
      el("p", { class: "hint", text: "A hold stays until staff sign off that office. A sign-off only counts if it is newer than the latest import." }));
  }

  function lookupForm() {
    const input = el("input", { id: "lookup-id", name: "student_id", inputmode: "numeric", autocomplete: "off",
                                maxlength: "10", placeholder: "2026-12345" });
    const form = el("form", { id: "lookup-form", class: "row" },
      field("lookup-id", "Student ID", input), el("button", { type: "submit", text: "Look up" }));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      lookup(input.value.trim());
    });
    return form;
  }

  function verifyPanel() {
    const box = el("textarea", { id: "slip-text", name: "slip", rows: "4", spellcheck: "false",
                                 autocomplete: "off", placeholder: "Paste the text of the slip here" });
    const verdict = el("div", { role: "status" });
    const button = el("button", { type: "submit", text: "Verify slip" });
    const form = el("form", { id: "verify-form" }, field("slip-text", "Slip text", box), el("p", {}, button));
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const token = box.value.replace(/\s+/g, "");
      if (token.length < 20 || token.length > 800) {
        verdict.replaceChildren(el("div", { class: "verdict invalid", text: "Paste the full text of the slip." }));
        return;
      }
      button.disabled = true;
      try {
        const out = await api.verifySlip(token);
        if (stillMine()) verdict.replaceChildren(verdictBox(out));
      } catch (error) {
        if (stillMine()) verdict.replaceChildren(el("p", { class: "notice error", text: error.message }));
      } finally {
        button.disabled = false;
      }
    });
    return el("div", {}, el("h3", { text: "Verify a clearance slip" }), form, verdict);
  }

  function reportPanel() {
    async function download(format, button) {
      button.disabled = true;
      try {
        const { blob, filename } = await api.report(format);
        if (!stillMine()) return;
        const url = URL.createObjectURL(blob);
        const link = el("a", { href: url, download: filename });
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        say(`Downloaded ${filename}.`, "ok");
      } catch (error) {
        if (stillMine()) say(error.message, "error");
      } finally {
        button.disabled = false;
      }
    }
    const csv = el("button", { type: "button", id: "report-csv", text: "Download CSV" });
    const json = el("button", { type: "button", id: "report-json", class: "secondary", text: "Download JSON" });
    csv.addEventListener("click", () => download("csv", csv));
    json.addEventListener("click", () => download("json", json));
    return el("div", {}, el("h3", { text: "Registrar report" }),
      el("p", { class: "hint", text: "One row per student. Student IDs are masked, and there are no names, reasons or amounts." }),
      el("div", { class: "row" }, csv, json));
  }

  root.replaceChildren(el("h2", { text: `${page.title} staff` }),
    el("p", { class: "hint", text: page.intro }),
    message, el("h3", { text: "Look up a student" }), lookupForm(), result, verifyPanel(),
    ...(page.report ? [reportPanel()] : []));
}
