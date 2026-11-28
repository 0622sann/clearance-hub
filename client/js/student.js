import { el } from "./dom.js";

export function renderStudent(root, session) {
  root.replaceChildren(
    el("h2", { text: "Your clearance" }),
    el("p", { class: "hint", text: "The student screen arrives in the next batch." }),
  );
}