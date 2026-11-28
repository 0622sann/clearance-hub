import { el } from "./dom.js";

export function renderStaff(root, session) {
  root.replaceChildren(
    el("h2", { text: "Staff" }),
    el("p", { class: "hint", text: "The staff screen arrives in a later batch." }),
  );
}