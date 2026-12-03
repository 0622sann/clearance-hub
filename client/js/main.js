import { api, session, setUnauthorizedHandler, ApiError } from "./api.js";
import { renderStudent } from "./student.js";
import { renderStaff, staffTabs } from "./staff.js";
import { el, icon, toast } from "./dom.js";
import { OFFICE_LABEL, OFFICE_ICON } from "./ui.js";

const $ = (id) => document.getElementById(id);
const views = { login: $("view-login"), student: $("view-student"), staff: $("view-staff") };

// Static markup asks for icons with data-icon="name"; fill them in once.
document.querySelectorAll("[data-icon]").forEach((node) => {
  node.replaceChildren(icon(node.dataset.icon, Number(node.dataset.size) || 20));
});

function currentTab() {
  return location.hash.replace(/^#\/?/, "").split(/[/?]/)[0] || "home";
}

function renderNav(current, tab) {
  const nav = $("nav");
  const tabs = current && current.role === "staff" ? staffTabs(current.office) : [];
  nav.hidden = tabs.length === 0;
  const active = tabs.some((item) => item.tab === tab) ? tab : "home";
  nav.replaceChildren(...tabs.map((item) => {
    const link = el("a", { class: "nav-link", href: `#/${item.tab}` }, icon(item.icon, 18), el("span", { text: item.label }));
    if (item.tab === active) link.setAttribute("aria-current", "page");
    return link;
  }));
}

function route({ focus = false } = {}) {
  const current = session.get();
  for (const view of Object.values(views)) view.hidden = true;
  $("session").hidden = !current;
  document.body.dataset.view = current ? current.role : "login";
  renderNav(current, currentTab());
  if (!current) {
    views.login.hidden = false;
    $("username").focus();
    return;
  }
  const staff = current.role === "staff";
  $("who").textContent = current.username;
  $("role").textContent = staff ? `${OFFICE_LABEL[current.office] || "Staff"} staff` : "Student";
  $("avatar").replaceChildren(icon(staff ? (OFFICE_ICON[current.office] || "user") : "user", 20));
  if (staff) {
    views.staff.hidden = false;
    renderStaff(views.staff, current, currentTab());
  } else {
    views.student.hidden = false;
    renderStudent(views.student, current);
  }
  if (focus) {
    window.scrollTo(0, 0);
    $("main").focus({ preventScroll: true });
  }
}

window.addEventListener("hashchange", () => route({ focus: true }));

setUnauthorizedHandler(() => {
  session.clear();
  route();
  toast("Your session has ended. Please log in again.", "error");
});

$("notice").addEventListener("click", () => $("notice").classList.remove("show"));

// ---- login form ----
const passwordInput = $("password");
const loginAlert = $("login-alert");

$("toggle-password").addEventListener("click", () => {
  const show = passwordInput.type === "password";
  passwordInput.type = show ? "text" : "password";
  $("toggle-password").setAttribute("aria-pressed", String(show));
  $("toggle-password").setAttribute("aria-label", show ? "Hide password" : "Show password");
  $("toggle-password").replaceChildren(icon(show ? "eye-off" : "eye", 20));
  passwordInput.focus();
});

function capsLockCheck(event) {
  $("caps-warning").hidden = !(event.getModifierState && event.getModifierState("CapsLock"));
}
passwordInput.addEventListener("keydown", capsLockCheck);
passwordInput.addEventListener("keyup", capsLockCheck);
passwordInput.addEventListener("blur", () => { $("caps-warning").hidden = true; });

function loginFailed(text) {
  loginAlert.replaceChildren(icon("alert", 16), el("span", { text }));
  loginAlert.hidden = false;
  const card = document.querySelector(".login-card");
  card.classList.remove("shake");
  void card.offsetWidth;                          // restart the shake if it is already running
  card.classList.add("shake");
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("login-button");
  const label = button.querySelector(".label");
  button.disabled = true;
  button.classList.add("loading");
  label.textContent = "Logging in…";
  loginAlert.hidden = true;
  toast("");
  try {
    const result = await api.login($("username").value.trim(), $("password").value);
    session.set({ token: result.token, role: result.role, username: result.username,
                  student_id: result.student_id, office: result.office ?? null, expires_at: result.expires_at });
    $("password").value = "";
    history.replaceState(null, "", "#/");         // start on the home page; replaceState does not fire hashchange
    route({ focus: true });
  } catch (error) {
    $("password").value = "";
    const wrong = error instanceof ApiError && error.status === 401;
    loginFailed(wrong ? "Wrong username or password." : error.message);
    $("password").focus();
  } finally {
    button.disabled = false;
    button.classList.remove("loading");
    label.textContent = "Log in";
  }
});

$("logout").addEventListener("click", async () => {
  try { await api.logout(); } catch { /* the token is dropped below either way */ }
  session.clear();
  history.replaceState(null, "", "#/");
  route();
  toast("You have been logged out.", "ok");
});

route();