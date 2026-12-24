"use strict";
// Everything a person or a model wrote goes on the page as text, never as HTML.
const $ = (id) => document.getElementById(id);
const HUMAN = -1;

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in el ? (el[k] = v) : el.setAttribute(k, v);
  el.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));
  return el;
}

function svg(tag, attrs) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

const ICONS = {
  back: "M15 5l-7 7 7 7",
  send: "M12 19.5V5M5.5 11.5L12 5l6.5 6.5",
  end: "M2.5 14.6c5.2-5 13.8-5 19 0l-2.2 3-4.4-1.5v-2.7c-1.9-.5-3.9-.5-5.8 0v2.7l-4.4 1.5Z",
  bulb: "M9 18.5h6M10 21.5h4M12 2.5a6.5 6.5 0 0 0-3.8 11.8c.6.5.9 1.1.9 1.8h5.8c0-.7.3-1.3.9-1.8A6.5 6.5 0 0 0 12 2.5Z",
  mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21",
};
function icon(name) {
  const el = svg("svg", { class: "icon", viewBox: "0 0 24 24", "aria-hidden": "true" });
  el.append(svg("path", { d: ICONS[name] }));
  return el;
}
const face = (name) => h("span", { className: "face", ariaHidden: "true", textContent: [...name][0]?.toUpperCase() });
const narrow = matchMedia("(max-width: 960px)");  // where each talk is a page of its own, as in style.css

// --- movement --------------------------------------------------------------------------------

const still = matchMedia("(prefers-reduced-motion: reduce)");
const RESPONSE = 0.4;  // seconds. Every spring here settles without a bounce.
const SPRING = "linear(0, 0.113, 0.317, 0.511, 0.666, 0.778, 0.856, 0.908, 0.942, 0.964, 0.978, 0.986, 0.992, 0.995, 1)";  // the same one, for the browser to play
const EASE = CSS.supports("transition-timing-function", SPRING) ? SPRING : "cubic-bezier(.2, .8, .2, 1)";

/** Slide something in from where it lives. It never blocks a tap, and becomes a fade for anyone who has asked for less movement. */
function arrive(from, ...els) {
  for (const el of els) el?.animate([still.matches ? { opacity: 0 } : { opacity: 0.3, transform: from }, {}], { duration: 510, easing: EASE });
}

/** The highlight behind the tabs. It follows a finger exactly, keeps its speed when let go, and can be caught on the way. */
const thumb = { at: 0, speed: 0, frame: 0 };  // `at` runs from 0, the first tab, to 1
function putThumb(at) {
  thumb.at = at;
  $("thumb").style.transform = `translateX(${at * 100}%)`;
}
function slideThumb(to) {
  cancelAnimationFrame(thumb.frame);
  const off = thumb.at - to, speed = thumb.speed, w = (2 * Math.PI) / RESPONSE, start = performance.now();
  if (still.matches) return putThumb(to);
  thumb.frame = requestAnimationFrame(function step(now) {
    const t = Math.max(0, now - start) / 1000, fade = Math.exp(-w * t), push = speed + w * off;
    putThumb(to + (off + push * t) * fade);
    thumb.speed = (speed - w * push * t) * fade;
    if (Math.abs(thumb.at - to) > 0.001 || Math.abs(thumb.speed) > 0.01) thumb.frame = requestAnimationFrame(step);
    else { putThumb(to); thumb.speed = 0; }
  });
}
{
  const bar = $("thumb").parentElement;
  let drag = null;
  bar.addEventListener("pointerdown", (e) => {
    cancelAnimationFrame(thumb.frame);
    thumb.speed = 0;
    drag = { x: e.clientX, at: thumb.at, moved: false, trail: [] };
  });
  bar.addEventListener("pointermove", (e) => {
    if (!drag || (!drag.moved && Math.abs(e.clientX - drag.x) < 10)) return;
    if (!drag.moved) { drag.moved = true; drag.x = e.clientX; bar.setPointerCapture(e.pointerId); }
    const width = $("thumb").offsetWidth, end = $("tab-book").disabled ? 0 : 1, to = drag.at + (e.clientX - drag.x) / width;
    const over = to < 0 ? to : Math.max(0, to - end);  // past the end it resists, rather than stopping dead
    putThumb(Math.min(end, Math.max(0, to)) + (over * 0.55) / (1 + 0.55 * Math.abs(over)) / 4);
    drag.trail = [...drag.trail.filter((p) => e.timeStamp - p.t < 80), { x: e.clientX / width, t: e.timeStamp }];
  });
  const drop = (e) => {
    if (!drag) return;
    const { moved, trail } = drag, first = trail[0], last = trail.at(-1);
    drag = null;
    if (!moved) return slideThumb($("panel-book").hidden ? 0 : 1);  // a tap: the button itself does the rest
    thumb.speed = last.t > first.t && e.timeStamp - last.t < 80 ? ((last.x - first.x) / (last.t - first.t)) * 1000 : 0;
    showTab(thumb.at + thumb.speed * 0.099 > 0.5 && !$("tab-book").disabled ? "book" : "tree");  // where a flick would have carried it
  };
  bar.addEventListener("pointerup", drop);
  bar.addEventListener("pointercancel", drop);
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  };
  let response;
  try {
    response = await fetch("/api" + path, options);
  } catch {
    throw new Error("Can't reach the app. Is it still running in your terminal?");
  }
  const data = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(data.detail || `Something went wrong (${response.status}).`), { status: response.status });
  return data;
}

const state = { config: null, run: null, seen: "", selected: null, reply: null, timer: 0, watched: false };
const feedback = new Map();  // "How did I do?" boxes, by run and last message, kept so a redraw can't lose an answer
let held = false;  // a finger or button is down
addEventListener("pointerdown", () => { held = true; }, true);
for (const up of ["pointerup", "pointercancel"]) addEventListener(up, () => { held = false; }, true);

function complain(error) {
  $("alert").textContent = error ? error.message : "";
  $("alert").hidden = !error;
}

/** Run something from a click: one at a time, and show what went wrong. */
async function act(button, work) {
  complain(null);
  button.disabled = true;
  try { await work(); } catch (e) { complain(e); } finally { button.disabled = false; }
}

// Same rules as Money.show in models.py.
function amount(x, unit = state.run.situation.money.unit) {
  const n = Math.abs(x).toLocaleString("en-US", { maximumFractionDigits: 6 });
  const sign = x < 0 ? "-" : "";
  if (["$", "€", "£", "₹", "¥"].includes(unit)) return sign + unit + n;
  return sign + n + (unit === "%" ? "%" : " " + unit);
}

// --- setup ----------------------------------------------------------------------------------

const EXAMPLES = {
  raise: { you: "A product designer, three years on the team", them: "My manager, who is fair but always busy", goal: "A 20% raise at my yearly review", facts: "I led the redesign that shipped in June\nSupport tickets fell by a third after it launched\nMy pay hasn't changed in two years", unit: "%", today: 0, target: 20 },
  rent: { you: "A tenant for four years", them: "My landlord, who owns two flats and handles them alone", goal: "Lower my rent when the lease renews", facts: "I have never paid late\nI fixed the kitchen tap myself\nI'm happy to sign for two years", unit: "$", today: 2000, target: 1700 },
  career: { you: "An accountant, 27", them: "My father, who worked hard to pay for my degree", goal: "His blessing to leave accounting and train as a chef", facts: "I have six months of savings\nA local restaurant has offered me a trainee place" },
};

function showMoney() {
  const on = $("form").hasMoney.checked;
  $("money").hidden = !on;
  for (const name of ["unit", "today", "target"]) $("form")[name].required = on;
}

$("form").hasMoney.addEventListener("change", showMoney);
$("form").addEventListener("change", showUsage);

// What you typed is still there if the page closes before you start.
const DRAFT = "multiverse-draft", TYPED = ["you", "them", "goal", "facts", "unit", "today", "target"];
function keepDraft() {
  const f = $("form"), draft = Object.fromEntries(TYPED.map((x) => [x, f[x].value]));
  if (!f.hasMoney.checked) delete draft.unit;
  try { localStorage.setItem(DRAFT, JSON.stringify(draft)); } catch { /* storage is off */ }
  showTopic();
}
for (const kind of ["input", "change"]) $("form").addEventListener(kind, keepDraft);
/** Beside the button that calls at once, say what the call will be about. */
function showTopic() {
  const goal = $("form").goal.value.trim();
  $("topic").textContent = goal ? `This will be about: ${goal.length > 90 ? goal.slice(0, 90) + "…" : goal}.`.replace(/([.?!])\.$/, "$1") + " You can change it below." : "It uses the raise example unless you fill in your own below.";
}

/** Only on the phone page, where a rehearsal can use the person's own Claude plan. */
const withClaude = () => Boolean(state.config?.claude) && $("form").who.value === "claude";
function showUsage() {
  const f = $("form"), about = withClaude() && state.config.messages[f.hasMoney.checked ? "number" : "none"][f.rounds.value];
  $("usage").hidden = !about;
  if (about) $("usage").textContent = `Takes about ${about} messages from your Claude plan and several minutes. Keep the page open. What you type here is sent to Claude, so leave out names you wouldn't share.`;
}
$("form").who.addEventListener("change", () => { if (withClaude()) $("form").rounds.value = "0"; });
function fillIn(example) {
  const form = $("form");
  for (const name of TYPED) form[name].value = example[name] ?? "";
  form.hasMoney.checked = "unit" in example;
  showMoney();
  showUsage();
  keepDraft();
}
try { fillIn(JSON.parse(localStorage.getItem(DRAFT)) ?? {}); } catch { showTopic(); /* storage is off */ }
for (const button of document.querySelectorAll("[data-example]")) {
  button.addEventListener("click", () => {
    fillIn(EXAMPLES[button.dataset.example]);
    $("start").focus();
  });
}

/** Start a rehearsal from the form, and return its id. */
async function begin(choices = {}) {
  const f = $("form");
  const { id } = await api("/runs", {
    you: f.you.value, them: f.them.value, goal: f.goal.value,
    facts: f.facts.value.split("\n").map((x) => x.trim()).filter(Boolean),
    money: f.hasMoney.checked ? { unit: f.unit.value, today: Number(f.today.value), target: Number(f.target.value) } : null,
    rounds: Number(f.rounds.value), budget: Number(f.budget.value), ai: withClaude(), ...choices,
  });
  return id;
}

$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  act($("start"), async () => { location.hash = await begin(); });
});

// Straight into a call: people to talk to, without the talks they would have by themselves. Claude answers you if it can.
let callNext = null;  // the rehearsal to start talking in as soon as it is on screen
for (const button of document.querySelectorAll(".talk-now")) button.addEventListener("click", () => {
  const f = $("form");
  if (!Ears.possible) return complain(new Error(Ears.blocked));
  if (![f.you, f.them, f.goal].some((x) => x.value.trim())) fillIn(EXAMPLES.raise);
  if (!f.reportValidity()) return;
  Voice.warmUp(true);
  Ears.wake();
  act(button, async () => {
    location.hash = callNext = await begin({ practice: true, ai: false });
  });
});

// --- moving between pages --------------------------------------------------------------------

async function route() {
  clearTimeout(state.timer);
  hangUp();
  complain(null);
  const id = location.hash.slice(1);
  Object.assign(state, { run: null, seen: "", selected: null, reply: null, watched: false });
  $("delete").textContent = DELETE;
  $("delete-all").textContent = DELETE_ALL;
  showNote();
  $("setup").hidden = Boolean(id);
  $("run").hidden = true;
  $("new-link").hidden = !id;
  $("brand").hidden = Boolean(id);
  if (!id) listPast();
  if (id) await poll(id);
  backToCall(id);
  if (history.state?.talk && !$("run").classList.contains("reading")) history.back();  // reloaded during a talk that is no longer open
}

async function listPast() {
  try {
    const runs = await api("/runs");
    $("past-box").hidden = !runs.length;
    $("past").replaceChildren(...runs.map((r) => h("li", {}, h("a", { href: "#" + r.id }, h("span", { textContent: r.goal }, h("small", { textContent: about(r) })), icon("back")))));
  } catch (e) { complain(e); }
}
function about(r) {
  const made = new Date(/Z$/.test(r.created) ? r.created : r.created.replace(" ", "T") + "Z"), today = made.toDateString() === new Date().toDateString();
  return [today ? "Today" : made.toLocaleDateString("en-US", { month: "short", day: "numeric" }), r.practice ? "Practice" : r.demo ? "Demo" : "Real AI",
    { running: "Still going", stopped: "Stopped", failed: "Paused" }[r.status], r.tries && `You practiced ${times(r.tries)}`].filter(Boolean).join(" · ");
}
const times = (n) => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`);

async function poll(id) {
  // ponytail: refetches the whole tree each second. A few hundred short rows on localhost; stream changes if it grows.
  try {
    const run = await api("/runs/" + id);
    if (location.hash.slice(1) !== id) return;
    const first = !state.run, wasRunning = state.run?.status === "running";
    if (first || !held) {  // redrawing under a finger would lose the tap
      if (run.status === "running") state.watched = true;
      show(run);
      if (first) {
        showTab(run.playbook && !state.watched ? "book" : "tree");
        cancelAnimationFrame(thumb.frame);
        putThumb($("panel-book").hidden ? 0 : 1);  // nothing moved, so nothing slides
      }
      if (wasRunning && run.status !== "running") $("news").textContent = $("progress").textContent;
    }
    if (state.lost) complain(null);  // clears only its own message, not one from a button
    state.lost = false;
  } catch (e) {
    state.lost = true;
    complain(e);
    if (e.status === 404) {
      state.run = null;
      $("run").hidden = true;
      $("setup").hidden = false;
      return;
    }
  }
  if (location.hash.slice(1) === id && (!state.run || state.run.status === "running")) state.timer = setTimeout(poll, 1000, id);
}

async function reload() {
  const id = state.run.id, run = await api("/runs/" + id);
  if (state.run?.id === id) show(run);
}

/** Redraw only when something changed. */
function show(run) {
  const seen = JSON.stringify(run);
  state.run = run;
  if (seen === state.seen) return;
  state.seen = seen;
  render();
}

function showTab(name) {
  hangUp();
  for (const x of ["tree", "book"]) {
    $("tab-" + x).setAttribute("aria-selected", x === name);
    $("panel-" + x).hidden = x !== name;
  }
  slideThumb(name === "book" ? 1 : 0);
  if (state.run) offerBook();
}
function offerBook() {
  $("read-book").hidden = state.run.status === "running" || !state.run.playbook || !$("panel-book").hidden;
}
for (const x of ["tree", "book"]) {
  $("tab-" + x).addEventListener("click", () => showTab(x));
  $("tab-" + x).addEventListener("keydown", (e) => {
    const other = $(x === "tree" ? "tab-book" : "tab-tree");
    if (["ArrowLeft", "ArrowRight"].includes(e.key) && !other.disabled) { other.click(); other.focus(); }
  });
}
$("read-book").addEventListener("click", () => { showTab("book"); $("tab-book").focus(); });
$("stop").addEventListener("click", () => act($("stop"), async () => { await api(`/runs/${state.run.id}/stop`, {}); await reload(); }));
$("continue").addEventListener("click", () => act($("continue"), async () => {
  const id = state.run.id;
  await api(`/runs/${id}/continue`, {});
  clearTimeout(state.timer);
  await poll(id);
}));

const DELETE = "Delete this rehearsal", DELETE_ALL = "Delete all my rehearsals";
/** Deleting takes two taps. */
function onSecondTap(button, label, again, work) {
  button.addEventListener("click", () => {
    if (button.textContent !== label) return act(button, work);
    $("news").textContent = button.textContent = again;
    setTimeout(() => { button.textContent = label; }, 5000);
  });
}
onSecondTap($("delete"), DELETE, "Tap again to delete it for good", async () => { await api(`/runs/${state.run.id}/delete`, {}); location.hash = ""; });
onSecondTap($("delete-all"), DELETE_ALL, "Tap again to delete everything for good", async () => {
  try {
    for (let runs; (runs = await api("/runs")).length;) for (const { id } of runs) await api(`/runs/${id}/delete`, {});  // the list may hold only the newest
    feedback.clear();
    fillIn({});
    $("news").textContent = $("delete-all").textContent = "Everything was deleted";
  } finally { await listPast(); }
});
/** The same situation again, to change something or to play it out in full. */
$("again").addEventListener("click", () => {
  const { facts, money, ...s } = state.run.situation;
  fillIn({ ...s, facts: facts.join("\n"), ...money });
  addEventListener("hashchange", () => $("form").scrollIntoView(), { once: true });
  location.hash = "";
});
$("more-money").addEventListener("click", () => act($("more-money"), async () => { await api(`/runs/${state.run.id}/raise-limit`, {}); await reload(); }));

// --- the tree --------------------------------------------------------------------------------

/** Put each conversation on its own row. A split starts a new row below the talk it left. */
function layout(person) {
  const nodes = state.run.nodes.filter((n) => n.person === person);
  const kids = new Map(nodes.map((n) => [n.id, []]));
  for (const n of nodes) if (n.parent !== null) kids.get(n.parent)?.push(n);
  const talks = [], place = new Map();
  const walk = (start, depth) => {
    const talk = { start, nodes: [], row: talks.length };
    talks.push(talk);
    const splits = [];
    for (let n = start, d = depth; n; d++) {
      place.set(n.id, { row: talk.row, depth: d });
      talk.nodes.push(n);
      const next = kids.get(n.id).find((k) => k.round === n.round);
      for (const k of kids.get(n.id)) if (k !== next) splits.push([k, d + 1]);
      n = next;
    }
    // Latest split first, so no connecting line has to cross another row.
    for (const [k, d] of splits.reverse()) walk(k, d);
  };
  for (const root of nodes.filter((n) => n.parent === null)) walk(root, 0);
  return { talks, place };
}

const ink = (talk) => {
  const end = talk.nodes.at(-1);
  if (talk.start.round === HUMAN) return "var(--you)";
  return end.score === null ? "var(--waiting)" : `var(--s${Math.min(4, Math.floor(end.score * 5))})`;
};

function result(end) {
  const money = state.run.situation.money, points = money || end.score === null ? "" : `, ${Math.round(end.score * 100)}`;
  switch (end.status) {
    case "agreed": return "✓ " + (money ? amount(end.value) : "Agreed" + points);
    case "left": return "✕ Ended" + points;
    case "stalled": return "– No decision" + (money || !end.score ? "" : `, ${Math.round(end.score * 100)}`);
    case "open": return end.round === HUMAN ? "Your move" : state.run.status === "running" ? "Talking…" : "Unfinished";
    default: return "Doesn't count";
  }
}

const nodeOf = (id) => state.run.nodes.find((n) => n.id === id);
const pathTo = (id) => {
  const byId = new Map(state.run.nodes.map((n) => [n.id, n])), path = [];
  for (let n = byId.get(id); n; n = byId.get(n.parent)) path.unshift(n);
  return path;
};

/** The whole conversation a message belongs to: what led to it, then how it went on. */
function talkOf(id) {
  const path = pathTo(id);
  for (let n = path.at(-1); n;) {
    n = state.run.nodes.find((k) => k.parent === n.id && k.round === n.round);
    if (n) path.push(n);
  }
  return path;
}

function select(id) {
  tip();
  hangUp();
  state.selected = id;
  state.reply = null;
  openTalk();
  renderTree();
  renderScript();
  if (narrow.matches) {
    const here = $("script").querySelector(".here");
    if (here) here.scrollIntoView({ block: "center" }); else scrollTo(0, 0);
  }
}

/** On a phone a talk is a page of its own, so the phone's Back button should leave the talk, not the rehearsal. */
function openTalk() {
  if (!narrow.matches || $("run").classList.contains("reading")) return;
  if (!history.state?.talk) history.pushState({ talk: true }, "");  // it is there already if the page was reloaded during a talk
  $("run").classList.add("reading");
  arrive("translateX(60%)", $("script"));
}
function closeTalk(slide = true) {
  const row = document.querySelector(".row[aria-pressed=true]")?.dataset.key;
  hangUp();
  Object.assign(state, { selected: null, reply: null });
  renderTree();
  renderScript();
  const back = row && document.querySelector(`[data-key="${CSS.escape(row)}"]`);
  if (narrow.matches && slide) arrive("translateX(-30%)", ...document.querySelectorAll(".run-head, .tabs, .split > :first-child"));  // it left to the left, so it comes back from there
  back?.focus({ preventScroll: true });
  if (back) back.scrollIntoView({ block: "center" }); else scrollTo(0, 0);
}
/** Leave by the same way as the phone's Back button, so that the two never disagree about where you are. */
const leaveTalk = () => (history.state?.talk ? history.back() : closeTalk());
addEventListener("popstate", (e) => {  // some browsers slide the page themselves when you swipe back
  if (state.run && !history.state?.talk && $("run").classList.contains("reading") && narrow.matches) closeTalk(!e.hasUAVisualTransition);
});

function renderTree() {
  const run = state.run, root = getComputedStyle(document.documentElement), ROW = parseFloat(root.getPropertyValue("--row")) * parseFloat(root.fontSize);  // rem, so rows grow with the text
  const focused = document.activeElement?.dataset?.key;
  const chosen = new Set(state.selected ? talkOf(state.selected).map((n) => n.id) : []);
  const drawn = run.people.map((person) => layout(person.idx));
  // One scale for everybody. It leaves room to grow while the talks are going on, so that they don't shrink as you watch.
  const deepest = Math.max(run.status === "running" ? 11 : 3, ...drawn.flatMap(({ place }) => [...place.values()].map((p) => p.depth)));
  $("tree").replaceChildren(...run.people.map((person, i) => {
    const { talks, place } = drawn[i];
    const x = (p) => 3 + (p.depth / deepest) * 92, y = (p) => p.row * ROW + ROW / 2;
    const height = talks.length * ROW;
    const lines = svg("svg", { viewBox: `0 0 100 ${height || 1}`, preserveAspectRatio: "none", "aria-hidden": "true" });
    const dots = [];
    for (const talk of talks) {
      const color = ink(talk);
      talk.nodes.forEach((n, i) => {
        const at = place.get(n.id), from = place.get(n.parent);
        if (from) {
          const d = i ? `M${x(from)} ${y(from)}L${x(at)} ${y(at)}` : `M${x(from)} ${y(from)}C${x(from)} ${y(at)} ${x(from)} ${y(at)} ${x(at)} ${y(at)}`;
          const line = svg("path", { d, class: chosen.has(n.id) ? "on" : "" });
          line.style.setProperty("--c", color);
          lines.append(line);
        }
        const live = n.status === "open" && n === talk.nodes.at(-1) && run.status === "running" && n.round !== HUMAN;
        const dot = h("button", {
          type: "button", tabIndex: -1, ariaHidden: "true",
          className: ["dot", n.speaker, live && "live", n === talk.nodes.at(-1) && "last", chosen.has(n.id) && "path", n.id === state.selected && "on"].filter(Boolean).join(" "),
          onclick: () => select(n.id), onmouseenter: (e) => tip(e, n), onmouseleave: () => tip(),
        });
        dot.style.cssText = `left:${x(at)}%;top:${y(at)}px`;
        dot.style.setProperty("--c", color);
        dots.push(dot);
      });
    }
    const rows = talks.map((talk) => {
      const end = talk.nodes.at(-1), mine = talk.start.round === HUMAN;
      return h("button", {
        type: "button", className: "row", "data-key": "t" + talk.start.id, onclick: () => select(end.id),
        ariaPressed: String(chosen.has(end.id) && chosen.has(talk.start.id)),
      }, h("b", { textContent: result(end) }), h("span", { textContent: mine ? "You stepped in" : talk.start.tactic, title: mine ? "" : talk.start.tactic }));
    });
    const graph = h("div", { className: "graph" }, lines, ...dots);
    graph.style.height = height + "px";
    return h("section", { className: "person" },
      h("div", { className: "person-head" }, face(person.name), h("h2", { textContent: person.name }),
        h("button", { type: "button", className: "button quiet", "data-key": "p" + person.idx, textContent: "Practice", ariaLabel: `Practice with ${person.name} yourself`, onclick: () => stepIn(person.idx, null) })),
      h("div", { className: "lines" + (chosen.size ? " picked" : "") }, graph, h("div", { className: "rows" }, ...rows)));
  }));
  if (!run.people.length && run.status === "running") $("tree").append(h("p", { textContent: "Creating the people you'll talk to…" }));
  if (focused) document.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
}

function tip(event, node) {
  $("tip").hidden = !node;
  if (!node) return;
  $("tip").textContent = `${node.speaker === "you" ? "You" : "Them"}: ${node.say.length > 160 ? node.say.slice(0, 160) + "…" : node.say}`;
  const box = event.target.getBoundingClientRect(), size = $("tip").getBoundingClientRect();
  $("tip").style.left = Math.max(8, Math.min(innerWidth - size.width - 8, box.left)) + "px";
  $("tip").style.top = (box.top - size.height - 10 > 0 ? box.top - size.height - 10 : box.bottom + 10) + "px";
}

// --- one conversation, and stepping into it ----------------------------------------------------

function stepIn(person, parent, text = "") {
  hangUp();
  state.reply = { person, parent };
  if (parent === null) state.selected = null;
  openTalk();
  renderTree();
  renderScript();
  if (narrow.matches) {
    if (parent === null) scrollTo(0, 0); else $("composer").scrollIntoView({ block: "nearest" });
  }
  $("composer").text.value = text;
  // On a phone, focusing the box opens the keyboard over the button that saves you from typing.
  const talk = !text && canCall() && matchMedia("(pointer: coarse)").matches;
  (talk ? $("call-them").querySelector("button") : $("composer").text).focus();
}

function renderScript() {
  const run = state.run, box = $("script");
  const last = state.selected && talkOf(state.selected).at(-1);
  // Your own conversation carries on by itself while the other person has the last word.
  if (!state.reply && last && last.round === HUMAN && last.status === "open" && last.speaker === "them") state.reply = { person: last.person, parent: last.id };
  const reply = state.reply;
  $("run").classList.toggle("reading", Boolean(reply || last));
  if (!reply && !last) {
    box.replaceChildren(h("p", { className: "result", textContent: run.practice && !run.nodes.length ? "Tap Practice beside someone. Each of them reacts differently." : "Pick a conversation to read it. You can step in at any point and try your own words." }));
    return;
  }
  const talk = reply ? (reply.parent === null ? [] : pathTo(reply.parent)) : talkOf(state.selected);
  const person = run.people[reply ? reply.person : last.person], end = talk.at(-1);
  const parts = [h("button", { type: "button", className: "back", onclick: () => leaveTalk() }, icon("back"), "Conversations"),
    h("div", { className: "chat-head" }, face(person.name), h("h2", { textContent: person.name, ariaLevel: narrow.matches ? "1" : "2" }))];  // on a phone this is a page of its own
  if (!reply) parts.push(h("p", { className: "result", textContent: explain(end) }));
  if (talk.length) {
    const listen = h("button", { type: "button", id: "listen", className: "button quiet", onclick: () => {
      if (Voice.reading) return Voice.hush();
      complain(null);
      Voice.read(talk.map((n) => ({ you: n.speaker === "you", person: n.person, say: n.say }))).catch(complain);
    } });
    parts.push(listen);
  }
  for (const n of talk) {
    const you = n.speaker === "you";
    parts.push(h("div", { className: `speech ${n.speaker}${!reply && n.id === state.selected && n !== end ? " here" : ""}` },
      h("p", { className: "who" }, you ? "You" : "Them", h("span", { textContent: n.round !== HUMAN ? n.tactic : you ? "" : n.ai ? "Claude" : run.demo || n.ai === false ? "Pre-written" : "" })),
      h("p", { className: "said", textContent: n.say }),
      n.before !== null && n.note && n.status === "open" && h("p", { className: "why", textContent: "Why it split here: " + n.note }),
      you && !reply && h("button", { type: "button", className: "link", textContent: "Say something else here", onclick: () => stepIn(n.person, n.parent) })));
  }
  if (state.call) parts.push(callPanel());
  else if (reply) parts.push(composer(reply, talk));
  if (run.can_ask && end?.round === HUMAN && end.speaker === "them") parts.push(howDidIDo(end));
  if (person.secret) parts.push(secrets(person));
  box.replaceChildren(...parts);
  showVoice();
  if (state.call && document.activeElement === document.body) $("hang-up").focus({ preventScroll: true });  // redrawing took the focus away
}

/** Show the voice controls that work here and now. What works can change after the page has loaded. */
function showVoice() {
  if ($("listen")) {
    $("listen").hidden = !Voice.canRead;
    $("listen").textContent = Voice.reading ? "Stop reading" : "Listen to this talk";
  }
  if ($("hear-book")) {
    $("hear-book").hidden = !Voice.canRead;
    $("hear-book").textContent = Voice.reading ? "Stop reading" : "Listen to it";
  }
  showCall();
  if (!$("composer")) return;
  $("call-them").hidden = !canCall();
  showBlocked();
  $("speak").hidden = !Voice.canListen;
  $("speak").textContent = Voice.listening ? "Done" : "Speak";
  $("keyboard-mic").hidden = canCall() || Voice.canListen || !matchMedia("(pointer: coarse)").matches;
  $("aloud").hidden = !Voice.canRead;
}
addEventListener("voice", showVoice);

/** A button that asks Claude about a talk you had yourself, then shows the answer in its place. */
function howDidIDo(end) {
  const id = state.run.id, key = `${id}/${end.id}`;
  if (feedback.has(key)) return feedback.get(key);
  const box = h("div", { className: "feedback" }), talk = pathTo(end.id);
  const fill = (f) => {
    const from = talk.find((n) => n.id === f.node);
    box.replaceChildren(
      h("h3", { textContent: "What worked" }), h("p", { textContent: f.worked }),
      h("h3", { textContent: "What to change" }), h("p", { textContent: f.change }),
      h("h3", { textContent: `Instead of “${from.say.length > 80 ? from.say.slice(0, 80) + "…" : from.say}”` }), h("p", { className: "say", textContent: f.say }),
      h("button", { type: "button", className: "button quiet", textContent: "Try this line", onclick: () => stepIn(from.person, from.parent, f.say) }));
  };
  const ask = h("button", { type: "button", className: "button quiet", textContent: "How did I do?" });
  box.ask = async () => {
    const f = await api(`/runs/${id}/feedback`, { node: end.id });
    fill(f);
    return f;
  };
  ask.addEventListener("click", () => act(ask, async () => {
    ask.textContent = "Reading your talk…";
    try { await box.ask(); } finally { ask.textContent = "How did I do?"; }
  }));
  if (end.feedback) fill(end.feedback); else box.append(ask);
  feedback.set(key, box);
  return box;
}

function explain(end) {
  const run = state.run, money = run.situation.money;
  const score = end.score === null ? "" : money ? ` That is ${Math.round(end.score * 100)}% of the best deal this person could give.` : ` ${run.demo ? "It scored" : "The AI judge gave it"} ${Math.round(end.score * 100)} out of 100.`;
  const why = end.note && end.before === null ? " " + end.note : "";
  switch (end.status) {
    case "agreed": return (money ? `Agreed at ${amount(end.value)}.` : "Agreed.") + score + why;
    case "left": return "The talk ended without agreement." + (money ? "" : score + why);
    case "stalled": return "They ran out of time without deciding." + (money ? "" : score + why);
    case "stopped": return "Cut short by the spending limit.";
    case "open": return run.status === "running" ? "Still talking." : "Not finished.";
    default: return "This one doesn't count. " + (end.note ?? "");
  }
}

/** Say your line and show the answer. Returns it, or nothing if you have moved on by then. */
async function say(reply, text) {
  const id = state.run.id;
  const [, theirs] = await api(`/runs/${id}/say`, { ...reply, text });
  if (state.run?.id !== id) return;
  if (state.reply !== reply) return void await reload();
  Object.assign(state, { selected: theirs.id, reply: null });
  await reload();
  renderScript();
  return theirs;
}

// Hands-free: one tap, then the talk goes back and forth by voice, like a phone call.
// Only the phone page can listen (phone/ears), so elsewhere there is no `Ears` and none of this shows.
const CALLING = "multiverse-calling";
const canCall = () => typeof Ears !== "undefined";
$("talk").hidden = $("talk-own").hidden = !canCall();
/** Beside each hands-free button, say if it probably won't work here, and what to do. Never just hide the button. */
function showBlocked() {
  for (const p of canCall() ? document.querySelectorAll(".blocked") : []) {
    p.textContent = Ears.blocked;
    p.hidden = !Ears.blocked;
  }
}
showBlocked();
const ORDERS = [  // only when it is all you say, so that a line in the talk is never taken for one
  ["end", /^stop (listening|practicing)$|^(end|stop) (the |this )?(call|talk)$|^hang up$/],  // the small model often mishears "call"
  ["again", /^(start over|try again)$/],
  ["how", /^how did i do$/],
  ["hint", /^(give me |i need )?(a )?hint$|^help( me)?$|^what (should|do|can) i say$|^im stuck$/],
];

async function callThem(reply) {
  if (!Ears.possible) return complain(new Error(Ears.blocked));
  const call = state.call = { doing: "Getting ready…", heard: "", live: false, name: state.run.people[reply.person].name }, person = reply.person;
  const on = () => state.call === call;
  const now = (doing, heard = "", live = false) => { if (on()) { Object.assign(call, { doing, heard, live }); showCall(); } };
  const read = async (...lines) => {
    if (!on() || !Voice.canRead) return;
    const late = setTimeout(Voice.hush, 8000 + 100 * lines.reduce((sum, x) => sum + x.say.length, 0));  // some phones never report that they have finished
    try { await Voice.read(lines); } catch (e) { complain(e); } finally { clearTimeout(late); }
  };
  /** The app itself speaking, in the voice that isn't theirs. It also goes on the screen, whole or as a title and a line. */
  const tell = (text, title = text, line = "") => { now(title, line); return read({ you: true, say: text }); };
  let said = "", idea = "", began = false;
  complain(null);
  for (const a of $("script").getAnimations()) a.finish();  // a call can't fill the screen from inside something that is moving
  renderScript();
  if (narrow.matches) arrive("translateY(100%)", $("call"));
  try {
    Voice.warmUp(true);
    // Allowing the microphone reloads the page. This remembers where to come back to.
    try { sessionStorage.setItem(CALLING, JSON.stringify({ run: state.run.id, reply, at: Date.now() })); } catch { /* storage is off */ }
    now("Turning on the microphone…");
    await Ears.open((mb, of) => now(`Getting the speech model: ${mb} of ${of} MB`, "Only the first time."));
    if (!on()) return;
    began = true;
    try { sessionStorage.removeItem(CALLING); } catch { /* storage is off */ }
    navigator.wakeLock?.request("screen").then((lock) => { if (on()) call.lock = lock; else lock.release(); }, () => {});
    let level = 0;
    requestAnimationFrame(function pulse() {
      if (!on()) return;
      const loud = Ears.level;
      level += (loud - level) * (loud > level ? 0.5 : 0.12);  // quick to rise, slow to fall, like a breath
      $("call")?.style.setProperty("--level", level.toFixed(3));
      requestAnimationFrame(pulse);
    });
    await tell(reply.parent === null ? "They're listening. How would you open?" : "Go ahead.");
    while (on()) {
      const ready = idea ? "Listening. You could say:" : "Listening. Just talk.";
      now(ready, idea, true);
      said = await Ears.hear((text, talking) => now(talking ? "I hear you…" : text ? "Listening. Just talk." : ready, text || idea, true));
      if (said === null || !on()) return;
      if (!said) {
        await tell("Sorry, I didn't catch that.");
        continue;
      }
      const plain = said.toLowerCase().replace(/[^a-z ]/g, "").replace(/^((okay|ok|please|lets) )+/, "").trim();
      const order = ORDERS.find(([, words]) => words.test(plain))?.[0];
      const last = reply ? reply.parent : state.selected;
      if (order === "end") return hangUp();
      if (order === "again") {
        reply = state.reply = { person, parent: null };
        state.selected = null;
        renderTree();
        renderScript();
        await tell("From the top. How would you open?");
      } else if (order === "how" && !(state.run.can_ask && last !== null && nodeOf(last).round === HUMAN)) {
        await tell(state.run.can_ask ? "Say something to them first." : "That needs Claude, which isn't connected here.");
      } else if (order === "how" || (order === "hint" && reply)) {
        now(order === "how" ? "Reading your talk…" : "Finding you a line…");
        try {
          const f = order === "how" ? await howDidIDo(nodeOf(last)).ask() : await api(`/runs/${state.run.id}/hint`, reply);
          idea = f.say;  // it stays on the screen until you have answered
          await tell(`${order === "how" ? `What worked: ${f.worked} What to change: ${f.change} ` : ""}You could say: ${idea}`, "You could say:", idea);
        } catch (e) { await tell(e.message); }  // the talk itself is fine, so the call goes on
      } else if (!reply) {
        await tell("That talk is over. Say start over, or stop listening.");
      } else {
        said = Ears.digits(said, state.run.situation.money?.unit);
        now("They're thinking…", said);
        const theirs = await say(reply, said.slice(0, 2000));
        if (!theirs || !on()) return;
        said = idea = "";
        reply = state.reply;  // none once the talk has ended
        now("They're speaking…", theirs.say);
        await read({ person, say: theirs.say }, ...(reply ? [] : [{ you: true, say: explain(theirs) + (bestYet(theirs) ? " That's your best so far." : "") }]));
      }
    }
  } catch (e) {
    if (!on()) return;
    hangUp();
    if (said && $("composer")) $("composer").text.value = said;  // so that your line isn't lost
    complain(e);
    if (began && Voice.canRead) Voice.read([{ you: true, say: e.message }]).catch(() => {});  // you may not be looking
  }
}

/** Your own finished talks that have a score. */
const scored = (run) => run.nodes.filter((n) => n.round === HUMAN && n.score !== null);
const bestYet = (end) => end.score > 0 && scored(state.run).length > 1 && scored(state.run).every((n) => n.id === end.id || n.score < end.score);
function practiced(run) {
  const mine = run.nodes.filter((n) => n.round === HUMAN), goes = mine.filter((n) => n.speaker === "you" && !mine.some((m) => m.id === n.parent)).length;
  const best = run.situation.money && scored(run).filter((n) => n.value !== null).sort((a, b) => b.score - a.score)[0];
  return goes ? `You practiced ${times(goes)}${best ? `, best ${amount(best.value)}` : ""}.` : "";
}

/** Ends the call if there is one, and anything being read aloud. */
function hangUp() {
  Voice.stop();
  if (!state.call) return;
  state.call.lock?.release().catch(() => {});
  state.call = null;
  Ears.close();
  const old = $("call");
  if (state.run) renderScript();
  if (!old || !narrow.matches || document.hidden) return;
  // It came up from the bottom, so it goes back there. Only a picture of it: the page below already works.
  for (const el of [old, ...old.querySelectorAll("[id]")]) el.removeAttribute("id");
  Object.assign(old, { inert: true, ariaHidden: "true" });
  old.style.pointerEvents = "none";
  document.body.append(old);
  old.animate([{}, still.matches ? { opacity: 0 } : { transform: "translateY(100%)" }], { duration: 300, easing: "cubic-bezier(.4, 0, 1, 1)", fill: "forwards" }).onfinish = () => old.remove();
}
addEventListener("visibilitychange", () => { if (document.hidden) hangUp(); });  // never listen from a page nobody is looking at

function backToCall(id) {
  if (state.run?.people.length && callNext === id) {
    callNext = null;
    showTab("tree");
    const { people, nodes } = state.run, goes = (p) => nodes.filter((n) => n.person === p.idx && n.round === HUMAN && n.parent === null).length;
    stepIn(people.reduce((a, b) => (goes(b) < goes(a) ? b : a)).idx, null);  // whoever you have talked to least
    return void callThem(state.reply);
  }
  try {
    const was = JSON.parse(sessionStorage.getItem(CALLING));
    sessionStorage.removeItem(CALLING);
    if (!state.run || was?.run !== id || Date.now() - was.at > 60000) return;
    showTab("tree");
    stepIn(was.reply.person, was.reply.parent);
  } catch { /* storage is off, or that talk is gone */ }
}

function callPanel() {
  const orders = ["“give me a hint”", "“start over”", state.run.can_ask && "“how did I do”", "“stop listening”"].filter(Boolean);
  return h("div", { id: "call", className: "call" },
    h("h2", { textContent: state.call.name }),
    h("div", { className: "orb", ariaHidden: "true" }, icon("mic"), h("b", {}, h("i"), h("i"), h("i"))),
    h("p", { id: "doing", className: "doing", role: "status" }),
    h("p", { id: "heard", className: "heard" }),
    h("div", { className: "keys" },
      h("button", { type: "button", id: "hint", className: "key", onclick: () => Ears.say("hint") }, icon("bulb"), "Hint"),
      h("button", { type: "button", id: "cut-in", className: "key", onclick: Voice.hush }, icon("mic"), "Cut in"),
      h("button", { type: "button", id: "hang-up", className: "key stop", onclick: () => { hangUp(); $("call-them")?.querySelector("button").focus({ preventScroll: true }); } }, icon("end"), "End call")),
    h("p", { className: "hint", textContent: `You can also say ${orders.slice(0, -1).join(", ")} or ${orders.at(-1)}.` }));
}

function showCall() {
  if (!state.call || !$("call")) return;
  const { doing, heard, live } = state.call;
  if ($("doing").textContent !== doing) {
    $("doing").textContent = doing;
    $("call").scrollIntoView({ block: "nearest" });
  }
  $("heard").textContent = heard;
  $("call").dataset.turn = live ? "you" : Voice.reading ? "them" : "";
  $("cut-in").hidden = !Voice.reading;
  $("hint").hidden = Voice.reading;  // one or the other, so that End call never moves
  $("hint").disabled = !live;
}

function composer(reply, talk) {
  const send = h("button", { id: "send", className: "button", ariaLabel: "Send" }, icon("send"));
  const asked = talk.length ? "Your reply" : "How would you open?";
  const text = h("textarea", { name: "text", rows: 1, required: true, maxLength: 2000, placeholder: asked, ariaLabel: asked });
  text.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) form.requestSubmit(); });
  const speak = h("button", { type: "button", id: "speak", className: "button quiet", onclick: () => {
    complain(null);
    (Voice.listening ? Voice.finish() : Voice.listen(text)).catch(complain);
  } });
  const stuck = h("button", { type: "button", id: "stuck", className: "button quiet", onclick: () => act(stuck, async () => {
    const { say } = await api(`/runs/${state.run.id}/hint`, reply);
    text.value = [text.value.trim(), say].filter(Boolean).join("\n");
  }) }, icon("bulb"), "Give me a line");
  const aloud = h("input", { type: "checkbox", role: "switch", checked: Voice.aloud, onchange: () => { Voice.aloud = aloud.checked; } });
  const cancel = h("button", { type: "button", className: "button quiet", textContent: "Cancel", onclick: () => {
    hangUp();
    state.reply = null;
    if (talk.at(-1)?.round === HUMAN) state.selected = null;
    if (narrow.matches && !state.selected) return leaveTalk();
    renderTree();
    renderScript();
  } });
  const form = h("form", { id: "composer" },
    h("div", { id: "call-them" },
      h("button", { type: "button", className: "button big", onclick: () => callThem(reply) }, icon("mic"), "Talk hands-free"),
      h("p", { className: "hint", textContent: "Tap once, then just talk. Your voice is turned into text on this device. The first time downloads about 52 MB." }),
      h("p", { className: "blocked", hidden: true })),
    h("div", { className: "write" }, text, send),
    h("p", { id: "keyboard-mic", className: "hint", textContent: "To speak instead of typing, tap the microphone on your keyboard, if it has one." }),
    h("div", { className: "more" }, speak, stuck, cancel),
    h("label", { id: "aloud" }, "Read their replies aloud", aloud));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (send.disabled) return;
    Voice.hush();
    Voice.warmUp();
    act(send, async () => {
      speak.disabled = true;
      await Voice.finish();
      const line = text.value;
      // Your line goes up at once, and they start typing. If it fails, it goes back in the box.
      const mine = h("div", { className: "speech you" }, h("p", { className: "said", textContent: line }));
      const typing = h("div", { className: "speech them typing", role: "status" }, h("p", { className: "said" }, h("span", { className: "sr", textContent: "They're thinking…" }), h("i"), h("i"), h("i")));
      const sent = h("div", { id: "sent" }, mine, typing);
      form.before(sent);
      text.value = "";
      const touch = matchMedia("(pointer: coarse)").matches;
      let writing = false;  // on your next line already, even if there is no letter yet
      if (touch) text.blur();
      text.addEventListener("focus", () => { writing = touch; });
      try {
        const theirs = await say(reply, line);
        if (!theirs) return;
        if ((writing || text.value) && $("composer")) {
          $("composer").text.value = text.value;
          $("composer").text.focus();
        } else if (touch) {  // go to the reply, not to the box: that would open the keyboard over it
          const said = [...$("script").querySelectorAll(".speech")].at(-1);
          said.tabIndex = -1;
          said.focus();
        } else {
          ($("composer")?.text ?? $("script").querySelector("button"))?.focus();
          $("script").scrollTop = $("script").scrollHeight;
        }
        if (Voice.aloud && Voice.canRead) Voice.read([{ person: theirs.person, say: theirs.say }]).catch(complain);
      } catch (error) {
        text.value = [line, text.value].filter(Boolean).join("\n");
        throw error;
      } finally {
        sent.remove();
        speak.disabled = false;
      }
    });
  });
  return form;
}

function secrets(person) {
  const facts = [["Mood", person.secret.mood], ["Dealing with", person.secret.pressure], ["Moved by", person.secret.moved_by], ["Put off by", person.secret.put_off_by]];
  if (person.lim !== null) facts.unshift(["Furthest they could go", amount(person.lim)]);
  return h("details", {}, h("summary", { textContent: "What they were hiding" }),
    h("dl", {}, ...facts.map(([k, v]) => h("div", {}, h("dt", { textContent: k }), h("dd", { textContent: v })))));
}

// --- playbook --------------------------------------------------------------------------------

function renderBook() {
  const run = state.run, book = run.playbook, money = run.situation.money;
  $("tab-book").disabled = !book;
  if (!book) return;
  const line = (x, text, why) => [h("p", { className: "say", textContent: text }), why && h("p", { className: "why", textContent: why }),
    x.warning && h("p", { className: "warning", textContent: "⚠ Check this before you say it: " + x.warning })];
  const scored = run.openings.filter((o) => o.average !== null).sort((a, b) => b.average - a.average);
  const copy = h("button", { type: "button", className: "button quiet", textContent: "Copy playbook" });
  copy.addEventListener("click", () => act(copy, async () => {
    try { await navigator.clipboard.writeText(bookText(run)); } catch { throw new Error("Copying isn't allowed here. Select the text and copy it instead."); }
    copy.textContent = "Copied";
    setTimeout(() => { copy.textContent = "Copy playbook"; }, 2000);
  }));
  const listen = h("button", { type: "button", id: "hear-book", className: "button quiet", onclick: () => {
    if (Voice.reading) return Voice.hush();
    complain(null);
    const app = (say) => ({ person: 0, say }), you = (say) => ({ you: true, say });
    Voice.read([app("Open with:"), you(book.opening.say), ...(book.use.length ? [app("Lines that helped.")] : []), ...book.use.flatMap((x) => [app(x.when), you(x.say)]),
      ...book.if_no.flatMap((x) => [app(`If they say: ${x.they_say}`), you(x.you_say)])]).catch(complain);
  } });
  $("panel-book").replaceChildren(
    h("section", { className: "opening" }, h("h2", { textContent: "Open with" }), ...line(book.opening, book.opening.say, book.opening.when)),
    h("section", {}, h("h2", { textContent: "How each opening did" }),
      h("p", { className: "why", textContent: (money ? "Average share of the best possible deal" : "Average score from the AI judge") + ", across everyone you rehearsed with." }),
      h("div", { className: "bars" }, ...scored.flatMap((o) => {
        const bar = h("i", { title: o.say });
        bar.style.width = o.average * 100 + "%";
        return [h("span", { textContent: o.tactic }), h("div", {}, bar), h("b", { textContent: Math.round(o.average * 100) + "%" })];
      }))),
    h("section", {}, h("h2", { textContent: "Lines that helped" }), h("ul", {}, ...book.use.map((x) => h("li", {}, ...line(x, x.say, x.when).filter(Boolean))))),
    h("section", { className: "bad" }, h("h2", { textContent: "Lines that backfired" }), h("ul", {}, ...book.avoid.map((x) => h("li", {}, ...line({}, x.line, x.what_happened).filter(Boolean))))),
    h("section", {}, h("h2", { textContent: "If they say no" }), h("ul", {}, ...book.if_no.map((x) => h("li", {},
      h("p", { className: "say they" }, h("span", { className: "sr", textContent: "They say: " }), x.they_say), ...line(x, x.you_say).filter(Boolean))))),
    h("div", { className: "fine" }, h("div", { className: "more" }, listen, copy), h("p", { textContent: (run.demo ? "This is a demo playbook made of canned lines, so don't rely on it. " : run.checked ? "AI wrote these lines, and a second check looked for made-up facts and pressure tactics. " : "These lines couldn't be checked for made-up facts, so read them with care. ")
      + "These were practice partners. The real person may react differently." })));
  showVoice();
}

/** The playbook as plain text, to keep in your notes. */
function bookText({ situation, playbook: b }) {
  const warn = (x) => (x.warning ? `\n  Check first: ${x.warning}` : "");
  const part = (title, items) => (items.length ? `${title}\n${items.join("\n")}` : null);
  return [situation.goal,
    part("OPEN WITH", [`"${b.opening.say}"${warn(b.opening)}`]),
    part("LINES THAT HELPED", b.use.map((x) => `- "${x.say}" (${x.when})${warn(x)}`)),
    part("LINES THAT BACKFIRED", b.avoid.map((x) => `- "${x.line}" (${x.what_happened})`)),
    part("IF THEY SAY NO", b.if_no.map((x) => `- They say: "${x.they_say}"\n  You say: "${x.you_say}"${warn(x)}`)),
  ].filter(Boolean).join("\n\n");
}

// --- the run page ----------------------------------------------------------------------------

function render() {
  const run = state.run, running = run.status === "running", { finished, expected } = run.talks;
  const agreed = run.nodes.filter((n) => n.status === "agreed" && n.round !== HUMAN).length;
  document.title = `${run.goal ?? run.situation.goal} · Conversation Multiverse`;
  $("run").hidden = false;
  $("goal").textContent = run.situation.goal;
  const second = run.splits.count ? ` ${run.splits.better} of ${run.splits.count} second tries did better than the talk they split from.` : "";
  const paid = run.budget !== undefined && !run.demo;  // the phone page has no budget: it counts messages instead
  const spent = paid ? ` $${run.spent.toFixed(2)} of $${run.budget.toFixed(2)} spent.` : run.calls && !running ? ` ${run.calls} Claude messages used.` : "";
  const doing = run.doing ? ` ${run.doing} (message ${run.calls} of about ${Math.max(run.about, run.calls)}).` : "";
  const mine = practiced(run);
  $("progress").textContent = run.practice ? mine || "Just you and them, nothing played out for you." : {
    running: run.paused ? "Paused. Set ANTHROPIC_API_KEY and restart the app to go on." : finished < expected || doing ? `${finished} of ${expected} conversations finished.${doing}` : "Writing your playbook…",
    done: `${finished} conversations finished, ${agreed} in agreement.${second}`,
    stopped: `Stopped after ${finished} conversation${finished === 1 ? "" : "s"}.`,
    failed: run.error,
  }[run.status] + spent + (mine && " " + mine);
  $("bar").hidden = !running;
  Object.assign($("bar"), { max: expected || 1, value: finished });
  $("stop").hidden = !running;
  $("continue").hidden = !run.can_continue;
  $("again").hidden = running;
  $("again").textContent = run.practice ? "Play out every way it could go" : "Change it and run again";
  $("thumb").parentElement.hidden = Boolean(run.practice);  // no talks of its own, so no playbook
  showNote();
  offerBook();
  $("more-money").hidden = !paid || running || run.budget - run.spent > 0.5;
  const money = run.situation.money;
  const swatch = (color, text) => { const i = h("i"); i.style.setProperty("--c", color); return h("span", {}, i, text); };
  const ramp = h("span", { className: "ramp" }, ...[0, 1, 2, 3, 4].map((s) => { const i = h("i"); i.style.setProperty("--c", `var(--s${s})`); return i; }));
  $("legend").replaceChildren(h("span", {}, "Poor", ramp, money ? "Best possible deal" : "Best score"), swatch("var(--you)", "You stepped in"), h("span", {}, "Solid dot: you. Hollow dot: them."));
  $("legend").hidden = !run.nodes.length;
  renderTree();
  if (!state.reply) renderScript();
  renderBook();
}

/** The demo warning belongs to demo rehearsals, and to the form when a demo is all there is. */
function showNote() {
  const run = state.run;
  $("demo-note").hidden = !(run ? run.demo && !(run.practice && run.can_ask) : state.config?.demo);
}

async function configure() {
  try {
    state.config = await api("/config");
    $("budget-field").hidden = !state.config.model;
    if ($("who-field").hidden && state.config.claude) $("form").rounds.value = "0";
    $("who-field").hidden = !state.config.claude;
    const kept = { account: "Kept privately in your Claude account, so they are on your other devices too.", browser: "Kept only in this browser, which may forget them when it closes.", computer: "Kept only on this computer." }[state.config.kept];
    for (const p of document.querySelectorAll(".kept")) p.textContent = kept ? (p.closest("details") ? "Rehearsals are k" + kept.slice(1) : kept) : "";
    showNote();
    showUsage();
  } catch (e) { complain(e); }
}

addEventListener("hashchange", () => { scrollTo(0, 0); route(); });
addEventListener("config", configure);
addEventListener("rehearsals", async () => {  // some arrived from the person's Claude account, or left it
  await configure();
  if (!location.hash.slice(1)) return listPast();
  if (!state.run) return route();
  if (state.run.status !== "running") reload().catch(() => {});
});
(async () => {
  showMoney();
  await configure();
  await route();
})();
