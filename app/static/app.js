// Keeps the submission page up to date without reloading it.
// The server renders every page. This script swaps in only the parts that changed.
// Without JavaScript the forms still work, and a <noscript> tag reloads the page.

const POLL_MS = 1500;
const page = document.querySelector("#page");
const toast = document.querySelector("#toast");
const served = new Map(); // Part id -> the HTML the server last sent for it.
let actions = 0; // Goes up with every click, so a slow answer can't overwrite a newer one.
let misses = 0;

// Not form.action: the decision buttons are named "action", which hides it.
const address = (form) => form?.getAttribute("action");
const parts = (root) => [...root.querySelectorAll("[data-part]")];
parts(document).forEach((p) => served.set(p.id, p.innerHTML));

let toastTimer;
function say(message) {
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, 4000);
}

// Carries over what the server doesn't know: unsent text, chosen files, open details, the cursor.
function keepState(oldPart, newPart, sentForm) {
  const focused = oldPart.contains(document.activeElement) ? document.activeElement : null;
  for (const field of oldPart.querySelectorAll("input[id], textarea[id]")) {
    const match = newPart.querySelector(`#${field.id}`);
    // A different address means a different draft, so old text must not land in it.
    if (!match || field.form === sentForm || address(match.form) !== address(field.form)) continue;
    if (field.type === "file") {
      match.files = field.files;
    } else if (field.value !== field.defaultValue) {
      match.value = field.value;
    }
  }
  const opened = [...oldPart.querySelectorAll("details")];
  newPart.querySelectorAll("details").forEach((d, i) => { if (opened[i]?.open) d.open = true; });
  return () => {
    const match = focused?.id && document.getElementById(focused.id);
    if (!match) return;
    match.focus({ preventScroll: true });
    if (focused.selectionStart != null) match.setSelectionRange(focused.selectionStart, focused.selectionEnd);
  };
}

function show(html, sentForm) {
  const next = new DOMParser().parseFromString(html, "text/html");
  const nextPage = next.querySelector("#page");
  if (!nextPage) return false;
  const wasRunning = page.dataset.running;
  for (const incoming of parts(next)) {
    const current = document.getElementById(incoming.id);
    if (!current) return false;
    if (served.get(incoming.id) !== incoming.innerHTML) {
      served.set(incoming.id, incoming.innerHTML);
      const live = document.importNode(incoming, true);
      const restoreFocus = keepState(current, live, sentForm);
      current.replaceChildren(...live.childNodes);
      restoreFocus();
      current.classList.remove("changed");
      void current.offsetWidth; // Restarts the highlight.
      if (current.offsetParent) current.classList.add("changed"); // Not on a hidden tab.
    }
    current.hidden = incoming.hidden;
  }
  Object.assign(page.dataset, nextPage.dataset);
  selectTab(activeTab);
  if (wasRunning && !page.dataset.running) {
    say(page.dataset.failed ? "The agents stopped. See the message at the top of the page." : "The agents have finished.");
  }
  return true;
}

function setBusy(form, button) {
  const buttons = [...form.querySelectorAll("button")].map((b) => [b, b.disabled, b.innerHTML]);
  buttons.forEach(([b]) => { b.disabled = true; });
  if (button?.dataset.busy) button.textContent = button.dataset.busy;
  return () => buttons.forEach(([b, disabled, html]) => { b.disabled = disabled; b.innerHTML = html; });
}

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.matches("[data-live]")) return;
  event.preventDefault();
  const data = new FormData(form, event.submitter); // Read before the buttons are disabled.
  const done = setBusy(form, event.submitter);
  actions += 1;
  try {
    const answer = await fetch(address(form), { method: "POST", body: data });
    if (answer.ok && new URL(answer.url).pathname !== location.pathname) return location.assign(answer.url);
    const refused = answer.status === 422;
    if (!answer.ok && !refused) throw new Error(`The server answered ${answer.status}`);
    const html = await answer.text();
    done();
    if (!refused) form.reset();
    // When refused, keep the form's own text and files so nothing has to be entered again.
    if (!page || !show(html, refused ? null : form)) throw new Error("Unexpected page");
    [...document.querySelectorAll("[role=alert]")].find((a) => a.offsetParent)?.scrollIntoView({ block: "nearest" });
  } catch (error) {
    console.error(error);
    done();
    say("That didn't go through. Check your connection, then reload the page.");
  }
});

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  try {
    await navigator.clipboard.writeText(document.getElementById(button.dataset.copy).textContent);
    say("Email copied.");
  } catch {
    say("The browser blocked copying. Select the text and copy it.");
  }
});

// Tabs. Without JavaScript every panel shows and these are ordinary links down the page.
let activeTab = "p-overview";

function selectTab(id) {
  if (!document.querySelector(`.panel#${CSS.escape(id)}`)) return;
  activeTab = id;
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === id));
  document.querySelectorAll("[role=tab]").forEach((tab) => {
    const on = tab.getAttribute("aria-controls") === id;
    tab.setAttribute("aria-selected", on);
    tab.tabIndex = on ? 0 : -1;
  });
}

document.addEventListener("click", (event) => {
  const link = event.target.closest('a[href^="#p-"]');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  selectTab(link.hash.slice(1));
  history.replaceState(null, "", link.hash);
});

document.addEventListener("keydown", (event) => {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (!step || !event.target.matches("[role=tab]")) return;
  const tabs = [...document.querySelectorAll("[role=tab]")];
  const next = tabs[(tabs.indexOf(event.target) + step + tabs.length) % tabs.length];
  next.click();
  next.focus();
});

if (page) {
  selectTab(activeTab);
  if (location.hash.startsWith("#p-")) selectTab(location.hash.slice(1));
}

// While the agents work, ask for a tiny status and fetch the page only when it changes.
async function poll() {
  const before = actions;
  try {
    const answer = await fetch(page.dataset.progress);
    if (answer.redirected) return location.reload(); // Signed out.
    if (!answer.ok) throw new Error(`The server answered ${answer.status}`);
    const { state } = await answer.json();
    if (state !== page.dataset.state) {
      const html = await (await fetch(location.pathname)).text();
      if (before === actions) show(html);
    }
    misses = 0;
  } catch (error) {
    misses += 1;
    if (misses % 4 === 3) say("Can't reach the server. Still trying.");
  }
}

if (page) {
  (async function watch() {
    if (page.dataset.running) await poll();
    setTimeout(watch, POLL_MS);
  })();
}
