// Every call to the Hub goes through send(). The client never touches the database.
const SESSION_KEY = "hub.session";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export const session = {
  get() {
    try { return JSON.parse(sessionStorage.getItem(SESSION_KEY)); } catch { return null; }
  },
  set(value) { sessionStorage.setItem(SESSION_KEY, JSON.stringify(value)); },
  clear() { sessionStorage.removeItem(SESSION_KEY); },
};

let onUnauthorized = () => {};
export function setUnauthorizedHandler(handler) { onUnauthorized = handler; }

function friendly(status, data) {
  const detail = data && typeof data.detail === "string" ? data.detail : "";
  if (status === 401) return detail || "Please log in again.";
  if (status === 403) return "You are not allowed to do that.";
  if (status === 404) return detail || "Not found.";
  if (status === 409) return detail || "That cannot be done right now.";
  if (status === 429) return detail || "Too many attempts. Please wait a moment and try again.";
  if (status === 422) return "Please check what you entered and try again.";
  if (status === 503) return detail || "This service is unavailable right now. Please try again shortly.";
  return "Something went wrong. Please try again.";
}

async function send(method, path, { body, auth = true } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const current = session.get();
  if (auth && current) headers.Authorization = `Bearer ${current.token}`;
  let response;
  try {
    response = await fetch(path, {
      method, headers, cache: "no-store",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  if (response.status === 401 && auth && current) onUnauthorized();
  return response;
}

async function readJson(response) {
  try { return await response.json(); } catch { return null; }
}

async function json(method, path, options) {
  const response = await send(method, path, options);
  if (response.status === 204) return null;
  const data = await readJson(response);
  if (!response.ok) throw new ApiError(response.status, friendly(response.status, data));
  return data;
}

const enc = encodeURIComponent;

export const api = {
  login: (username, password) => json("POST", "/login", { body: { username, password }, auth: false }),
  logout: () => json("POST", "/logout"),
  myStatus: () => json("GET", "/me/status"),
  studentStatus: (id) => json("GET", `/students/${enc(id)}/status`),
  signoff: (id, office, note) =>
    json("POST", `/students/${enc(id)}/signoff`, { body: note ? { office, note } : { office } }),
  hold: (id, office, reason) => json("POST", `/students/${enc(id)}/hold`, { body: { office, reason } }),
  deadline: () => json("GET", "/deadline"),
  mySlip: () => json("GET", "/me/slip"),
  verifySlip: (token) => json("POST", "/slips/verify", { body: { token } }),
  async report(format) {
    const response = await send("GET", `/reports/registrar?format=${enc(format)}`);
    if (!response.ok) throw new ApiError(response.status, friendly(response.status, await readJson(response)));
    const match = /filename="([A-Za-z0-9_.-]+)"/.exec(response.headers.get("Content-Disposition") || "");
    return { blob: await response.blob(), filename: match ? match[1] : `clearance_report.${format}` };
  },
};