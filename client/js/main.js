import { api, session, setUnauthorizedHandler, ApiError } from "./api.js";
import { renderStudent } from "./student.js";
import { renderStaff } from "./staff.js";

const $ = (id) => document.getElementById(id);
const views = { login: $("view-login"), student: $("view-student"), staff: $("view-staff") };

function showNotice(text, kind = "info") {
  const box = $("notice");
  box.textContent = text;
  box.className = kind === "info" ? "notice" : `notice ${kind}`;
  box.hidden = !text;
}

function route() {
  const current = session.get();
  for (const view of Object.values(views)) view.hidden = true;
  $("session").hidden = !current;
  if (!current) {
    views.login.hidden = false;
    $("username").focus();
    return;
  }
  $("who").textContent = `${current.username} (${current.role})`;
  if (current.role === "staff") {
    views.staff.hidden = false;
    renderStaff(views.staff, current);
  } else {
    views.student.hidden = false;
    renderStudent(views.student, current);
  }
}

setUnauthorizedHandler(() => {
  session.clear();
  route();
  showNotice("Your session has ended. Please log in again.", "error");
});

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("login-button");
  button.disabled = true;
  showNotice("");
  try {
    const result = await api.login($("username").value.trim(), $("password").value);
    session.set({ token: result.token, role: result.role, username: result.username,
                  student_id: result.student_id, office: result.office ?? null, expires_at: result.expires_at });
    $("password").value = "";
    route();
  } catch (error) {
    $("password").value = "";
    const wrong = error instanceof ApiError && error.status === 401;
    showNotice(wrong ? "Wrong username or password." : error.message, "error");
  } finally {
    button.disabled = false;
  }
});

$("logout").addEventListener("click", async () => {
  try { await api.logout(); } catch { /* the token is dropped below either way */ }
  session.clear();
  route();
  showNotice("You have been logged out.", "ok");
});

route();