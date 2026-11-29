import { api, session as store } from "./api.js";
import { el, formatDateTime } from "./dom.js";
import { officeRow, overallBanner } from "./student.js";

const STUDENT_ID = /^\d{4}-\d{5}$/;
const VERDICTS = {
  ok: "Genuine slip, and the student is cleared right now.",
  malformed: "This is not a clearance slip.",
  bad_signature: "Forged or altered slip. Do not accept it.",
  expired: "This slip has expired.",
  no_longer_cleared: "The student is no longer cleared.",
  unknown_student: "The Registrar no longer lists this student.",
};

function field(id, label, control) {
  return el("div", {}, el("label", { for: id, text: label }), control);
}

function officeSelect(id) {
  return el("select", { id, name: "office" },
    el("option", { value: "LIBRARY", text: "Library" }),
    el("option", { value: "ACCOUNTING", text: "Accounting / Cashier" }));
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
  const stillMine = () => (store.get() || {}).token === current.token;
  const message = el("p", { class: "notice", role: "status", hidden: "" });
  const result = el("div");

  function say(text, kind = "info") {
    message.textContent = text;
    message.className = kind === "info" ? "notice" : `notice ${kind}`;
    message.hidden = !text;
  }

  function showStudent(status) {
    result.replaceChildren(
      el("h3", { text: status.name }),
      el("p", { class: "hint", text: `${status.student_id} · ${status.program_code} · Year ${status.year_level ?? "?"}` }),
      overallBanner(status),
      el("ul", { class: "offices" }, ...status.offices.map(officeRow)),
      decisionForms(status.student_id));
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

  function decisionForms(studentId) {
    const holdOffice = officeSelect("hold-office");
    const holdReason = el("input", { id: "hold-reason", name: "reason", minlength: "3", maxlength: "200",
                                     required: "", autocomplete: "off" });
    const holdForm = el("form", { id: "hold-form" },
      field("hold-office", "Office", holdOffice), field("hold-reason", "Reason for the hold", holdReason),
      el("p", {}, el("button", { type: "submit", text: "Place hold" })));
    holdForm.addEventListener("submit", (event) => {
      event.preventDefault();
      act(() => api.hold(studentId, holdOffice.value, holdReason.value.trim()), "Hold placed.", holdForm);
    });

    const signOffice = officeSelect("signoff-office");
    const signNote = el("input", { id: "signoff-note", name: "note", maxlength: "200", autocomplete: "off" });
    const signForm = el("form", { id: "signoff-form" },
      field("signoff-office", "Office", signOffice), field("signoff-note", "Note (optional)", signNote),
      el("p", {}, el("button", { type: "submit", class: "secondary", text: "Sign off" })));
    signForm.addEventListener("submit", (event) => {
      event.preventDefault();
      act(() => api.signoff(studentId, signOffice.value, signNote.value.trim()), "Signed off.", signForm);
    });

    return el("div", { class: "actions" }, el("h3", { text: "Staff decisions" }), holdForm, signForm,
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

  root.replaceChildren(el("h2", { text: "Staff tools" }), message,
    el("h3", { text: "Look up a student" }), lookupForm(), result, verifyPanel(), reportPanel());
}