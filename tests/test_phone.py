"""The phone demo: its in-page server must keep the same promises as the real one."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PHONE = Path(__file__).parent.parent / "phone"
CHECK = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"), files = process.argv.slice(1).map((f) => fs.readFileSync(f, "utf8"));
const saved = {};
const open = (pace = 1, claude) => {
  const c = vm.createContext({ PACE: pace, claude, setTimeout, console, structuredClone, Response, AbortController, fetch: () => assert.fail("went online"),
    amount: (x, unit) => x + unit, localStorage: { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; } } });
  for (const f of files) vm.runInContext(f, c);
  return async (path, body) => {
    const r = await c.fetch("/api" + path, body && { body: JSON.stringify(body) });
    return { status: r.status, data: await r.json() };
  };
};
const until = async (api, id, ok) => { for (;;) { const { data } = await api("/runs/" + id); if (ok(data)) return data; await new Promise((r) => setTimeout(r, 2)); } };
const base = { you: "me", them: "you", goal: "more", facts: [], rounds: 2 };
const over = (v) => v.status !== "running";
(async () => {
  let api = open();
  for (const money of [{ unit: "%", today: 0, target: 20 }, { unit: "$", today: 2000, target: 1700 }, null]) {
    const { data: { id } } = await api("/runs", { ...base, money });
    assert(!("lim" in ((await until(api, id, (v) => v.people.length)).people[0])), "secrets shown too early");
    const v = await until(api, id, over);
    assert.equal(v.status, "done"); assert.equal(v.talks.finished, 36); assert.equal(v.splits.count, 24); assert(v.playbook.opening.say);
    for (const n of v.nodes) {
      if (n.status === "open") continue;
      assert(n.score >= 0 && n.score <= 1);
      if (money && n.status === "agreed") assert((n.value - v.people[n.person].lim) * Math.sign(money.target - money.today) <= 1e-9, "past the hidden limit");
    }
    const by = Object.fromEntries(v.nodes.map((n) => [n.id, n]));
    for (const n of v.nodes) if (money && n.speaker === "you" && by[n.parent]) assert((n.offer - by[n.parent].offer) * Math.sign(money.target - money.today) >= 0, `asked for ${n.offer} after being offered ${by[n.parent].offer}`);
    const over_ = v.nodes.find((n) => n.status === "agreed");
    assert.equal((await api(`/runs/${id}/say`, { person: over_.person, parent: over_.id, text: "Hi" })).status, 409);
    const [mine, theirs] = (await api(`/runs/${id}/say`, { person: 0, parent: null, text: "Hello, could we talk?" })).data;
    assert(theirs.parent === mine.id && theirs.say);
    assert.equal((await api("/runs/" + id)).data.talks.finished, 36);  // yours don't change the rehearsal's count
  }
  assert.equal((await api("/runs", { ...base, goal: "  " })).status, 422);
  assert.equal((await api("/runs", { ...base, money: { unit: "%", today: 5, target: 5 } })).status, 422);
  assert.equal((await api("/runs/nope")).status, 404);

  // Close the page halfway, open it again: same rehearsal, still 36 talks.
  api = open(4);
  const { data: { id } } = await api("/runs", { ...base, money: null });
  await until(api, id, (v) => v.talks.finished >= 15);
  const frozen = saved["conversation-multiverse"];
  await api(`/runs/${id}/stop`, {});
  await new Promise((r) => setTimeout(r, 20));
  assert.equal((await api("/runs/" + id)).data.status, "stopped");
  saved["conversation-multiverse"] = frozen;
  const v = await until(open(), id, over);
  assert.equal(v.status, "done"); assert.equal(v.talks.finished, 36); assert.equal(v.splits.count, 24);

  // Practice with Claude, played here by a list of ready answers.
  const asked = [], answers = [];
  const sample = { json: async (input, options) => { asked.push(input); assert.equal(options.cache, false); const a = answers.shift(); if (a.code) throw a; return a; } };
  api = open(1, { use: async (name) => (name === "sample" ? sample : null) });
  const secret = { ...base, goal: "GOAL-TEXT", facts: ["FACT-TEXT"], money: { unit: "$", today: 2000, target: 1717 } };
  const { data: { id: ai } } = await api("/runs", secret);
  const done = await until(api, ai, over), lim = done.people[0].lim;
  const talkTo = (text, parent = null, run = ai) => api(`/runs/${run}/say`, { person: 0, parent, text });
  assert.equal(asked.length, 0, "the automatic talks must not use the person's Claude plan");

  answers.push({ say: "What's on your mind?", offer: null, action: "talk" });
  let [, them] = (await talkTo("Hi there")).data;
  assert(them.ai && them.say === "What's on your mind?" && them.status === "open");
  assert(asked[0].includes("Hi there") && !/GOAL-TEXT|FACT-TEXT|1717|1,717/.test(asked[0]), "Claude was told the person's plans");

  answers.push({ say: "Fine, 1.", offer: 1, action: "accept" }, { say: "Deal.", offer: lim, action: "accept" });
  [, them] = (await talkTo("Lower it to 1", them.id)).data;
  assert(them.status === "agreed" && them.value === lim && them.score === 1, "went past the hidden limit");
  assert(asked[2].includes("past your hard limit"));

  const before = (await api("/runs/" + ai)).data.nodes.length;
  answers.push({ say: "Ok, 1.", offer: 1, action: "talk" }, { say: "Ok, 1.", offer: 1, action: "talk" });
  assert.equal((await talkTo("Hi")).status, 409);
  for (const [bad, said] of [[[{ code: "rate_limited" }], /usage limit/], [[{ code: "upstream_error" }], /send it again/], [[{ say: 5 }, "?"], /Send that again/]]) {
    answers.push(...bad);
    const r = await talkTo("Hi");
    assert(r.status >= 400 && said.test(r.data.detail), r.data.detail);
  }
  assert.equal((await api("/runs/" + ai)).data.nodes.length, before, "a failed send left something behind");

  const { data: { id: plain } } = await api("/runs", { ...base, money: null });
  await until(api, plain, over);
  answers.push({ say: "Yes, go for it.", offer: 7, action: "accept" });
  [, them] = (await talkTo("Can I?", null, plain)).data;
  assert(them.status === "agreed" && them.score === null && them.offer === null);

  // Saying no to Claude goes back to pre-written replies, and doesn't ask again.
  answers.push({ code: "not_granted" });
  assert.match((await talkTo("Hi")).data.detail, /isn't allowed to use Claude/);
  const count = asked.length;
  [, them] = (await talkTo("Hi")).data;
  assert(them.say && !them.ai && asked.length === count);
  console.log("ok"); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


AI_CHECK = CHECK.split("(async () => {")[0] + r"""
// A stand-in for Claude that reads each prompt the way Claude would have to, and can misbehave on cue.
const claude = (trouble = {}) => {
  const asked = [];
  const json = async (prompt, { signal } = {}) => {
    const kind = Object.entries({ cast: "design practice partners", openings: "Write exactly 4 ways", coach: "speaking for the rehearser", people: "You are playing the other person",
      review: "find the moment", judge: "how well practice", playbook: "one-page playbook", check: "You check lines", feedback: "just practiced" }).find(([, text]) => prompt.includes(text))[0];
    asked.push({ kind, prompt });
    await new Promise((r) => setTimeout(r, 1));
    if (signal?.aborted) throw { code: "cancelled" };
    if (trouble[asked.length]) throw trouble[asked.length];
    const said = answer(kind, prompt);
    return trouble[kind] ? trouble[kind](said) : said;
  };
  const answer = (kind, prompt) => {
    const talks = [...prompt.matchAll(/^CONVERSATION (\d+)(?: \(you are PERSON (\d+)\))?\n([\s\S]*?)(?=\n\nCONVERSATION|\n\n(?:Reply|Say your))/gm)].map(([, id, person, text]) => ({ id: Number(id), person, text }));
    const limits = Object.fromEntries([...prompt.matchAll(/^PERSON (\d+)[\s\S]*?hard limit is \$?([\d.]+)/gm)].map(([, i, x]) => [i, Number(x)]));
    if (kind === "cast") return [0, 1, 2].map((i) => ({ name: "Type " + i, mood: "SECRET-mood", pressure: "SECRET-pressure", moved_by: "SECRET-moved", put_off_by: "SECRET-off", knows: "SECRET-knows" }));
    if (kind === "openings") return [0, 1, 2, 3].map((i) => ({ tactic: "Open " + i, say: `Opening ${i}`, offer: null }));
    if (kind === "people") return { replies: talks.map((t) => ({ id: t.id, tactic: "Counter", say: "I could do this.", offer: limits[t.person] ?? null, action: t.id % 5 ? "talk" : "leave" })) };
    if (kind === "coach") return talks.map((t) => ({ id: String(t.id), tactic: "Push", say: "Any more?", offer: "17%", action: /only this line/.test(t.text) ? "accept" : "talk" }));
    if (kind === "review") return talks.map((t) => ({ id: t.id, turn: 0, lesson: "Too soon.", alternatives: [1, 2, 3].map((i) => ({ tactic: "Again " + i, say: "Other line " + i, offer: null })) }));
    if (kind === "judge") return talks.map((t) => ({ id: t.id, score: 60, why: "A real step." }));
    if (kind === "playbook") return { opening: { say: "Opening 1", when: "Best" }, use: [{ say: "Use me", when: "Early" }, { say: "" }], avoid: [{ line: "Bad", what_happened: "Left" }], if_no: [{ they_say: "No", you_say: "Why?" }] };
    if (kind === "check") return [{ number: 1, reason: "Not in your facts." }, { number: 99, reason: "?" }];
    return { worked: "Clear ask.", change: "No reason given.", turn: 0, say: "Try this." };
  };
  return { asked, use: async () => ({ json }) };
};
const plan = { ...base, ai: true, rounds: 0, goal: "GOAL-TEXT", facts: ["FACT-TEXT"], money: { unit: "%", today: 0, target: 23 } };
const start = async (api, body = plan) => (await api("/runs", body)).data.id;
(async () => {
  // A whole rehearsal, in few messages, with everybody's secrets kept.
  let c = claude(), api = open(1, c), id = await start(api), v = await until(api, id, over);
  assert.equal(v.status, "done", v.error); assert.equal(v.demo, false); assert.equal(v.talks.finished, 12); assert.equal(v.talks.expected, 12);
  assert(c.asked.length <= v.about, `${c.asked.length} messages, promised about ${v.about}`); assert.equal(v.calls, c.asked.length);
  assert(v.nodes.every((n) => n.ai) && v.people[0].name === "Type 0" && v.checked);
  assert.equal(v.playbook.use.length, 1); assert.equal(v.playbook.use[0].warning, "Not in your facts.");
  for (const n of v.nodes.filter((n) => n.status === "agreed")) assert.equal(n.value, v.people[n.person].lim);
  for (const { kind, prompt } of c.asked) {
    if (kind === "people") assert(!/GOAL-TEXT|FACT-TEXT|23/.test(prompt.replace(/CONVERSATION \d+/g, "")), "the other person was told the plan");
    else assert(!prompt.includes("SECRET") && !prompt.includes("hard limit"), kind + " was told a secret");
  }

  // Second tries, and talks without a number, which need a judge.
  c = claude(); api = open(1, c); id = await start(api, { ...plan, money: null, rounds: 2 }); v = await until(api, id, over);
  assert.equal(v.status, "done", v.error); assert.equal(v.talks.finished, 36); assert.equal(v.splits.count, 24);
  assert(v.nodes.filter((n) => n.status !== "open").every((n) => n.score === 0.6)); assert(c.asked.length <= v.about, `${c.asked.length} of ${v.about}`);

  // Going past a hidden limit, skipping a talk: asked once more, then those talks don't count.
  c = claude({ people: ({ replies }) => replies.filter((x) => x.id !== 2).map((x) => (x.id === 1 ? { ...x, offer: 999, action: "accept" } : x)) });
  api = open(1, c); id = await start(api); v = await until(api, id, over);
  assert(v.nodes[0].status === "void" && v.nodes[1].status === "void"); assert.equal(v.talks.finished, 12); assert.equal(v.status, "done", v.error); assert(v.nodes.every((n) => n.value !== 999));

  // If nothing could be finished, Continue plays those talks again.
  let odd = true;
  c = claude({ people: (said) => (odd ? said.replies.map((x) => ({ ...x, offer: 999 })) : said) }); api = open(1, c); id = await start(api); v = await until(api, id, over);
  assert(v.status === "failed" && /No conversation/.test(v.error)); odd = false;
  await api(`/runs/${id}/continue`, {}); v = await until(api, id, over); assert.equal(v.status, "done", v.error); assert.equal(v.talks.finished, 12);

  // A judge who skips one, or answers with two numbers, leaves that talk without a score. It isn't guessed.
  c = claude({ judge: (all) => all.slice(1).map((x, i) => (i ? x : { ...x, score: "85/100" })) }); api = open(1, c); id = await start(api, { ...plan, money: null }); v = await until(api, id, over);
  assert.equal(v.status, "done", v.error); assert.equal(v.nodes.filter((n) => n.status !== "open" && n.score === null).length, 2);

  // The app around the page can cancel a request by itself. That is a pause with a reason, not a hang.
  c = claude({ 4: { code: "cancelled" } }); api = open(1, c); id = await start(api); v = await until(api, id, over); assert(v.status === "failed" && /tap Continue/.test(v.error));

  // One rehearsal with Claude at a time.
  c = claude(); api = open(1, c); id = await start(api); assert.equal((await api("/runs", plan)).status, 409); assert.equal((await api("/runs", { ...plan, ai: false })).status, 200);
  await until(api, id, over);

  // A usage limit halfway: it stops with a reason, and Continue neither loses nor repeats anything.
  c = claude({ 5: { code: "rate_limited" } }); api = open(1, c); id = await start(api); v = await until(api, id, over);
  assert(v.status === "failed" && /usage limit.*tap Continue/.test(v.error) && v.can_continue); assert.equal(c.asked.length, 5); assert.equal(v.calls, 4);
  const kept = v.nodes.map((n) => n.say);
  await api(`/runs/${id}/continue`, {}); v = await until(api, id, over);
  assert.equal(v.status, "done", v.error); assert.equal(v.talks.finished, 12); assert.deepEqual(v.nodes.slice(0, kept.length).map((n) => n.say), kept);
  assert.equal(c.asked.filter((x) => x.kind === "cast").length, 1);

  // Stop, then Continue at once.
  c = claude(); api = open(1, c); id = await start(api); await until(api, id, (v) => v.nodes.length > 20);
  await api(`/runs/${id}/stop`, {}); assert.equal((await api("/runs/" + id)).data.status, "stopped");
  await api(`/runs/${id}/continue`, {}); v = await until(api, id, over); assert.equal(v.talks.finished, 12); assert.equal(v.status, "done", v.error);
  const parents = v.nodes.filter((n) => n.parent !== null).map((n) => n.parent); assert.equal(new Set(parents).size, parents.length, "a talk was played twice");

  // Page closed halfway: nothing is asked again until the person taps Continue.
  c = claude(); api = open(1, c); id = await start(api); await until(api, id, (v) => v.nodes.length > 20);
  const frozen = saved["conversation-multiverse"]; await api(`/runs/${id}/stop`, {}); saved["conversation-multiverse"] = frozen;
  c = claude(); api = open(1, c); await new Promise((r) => setTimeout(r, 30));
  v = (await api("/runs/" + id)).data; assert(/Paused/.test(v.error) && v.can_continue); assert.equal(c.asked.length, 0);
  await api(`/runs/${id}/continue`, {}); v = await until(api, id, over); assert.equal(v.status, "done", v.error);

  // Unusable answers end with a reason, not a hang.
  for (const kind of ["cast", "openings", "playbook"]) { api = open(1, claude({ [kind]: () => ({ nonsense: 1 }) })); id = await start(api); v = await until(api, id, over); assert(v.status === "failed" && /couldn't be used/.test(v.error), kind); }
  for (const kind of ["people", "coach"]) { api = open(1, claude({ [kind]: () => ["?"] })); id = await start(api); v = await until(api, id, over); assert(/couldn't be used/.test(v.error) && v.nodes.every((n) => n.status !== "void")); }
  api = open(1, claude({ check: () => { throw { code: "rate_limited" }; } })); id = await start(api); v = await until(api, id, over); assert(v.status === "done" && v.checked === false && v.playbook);

  // Feedback on your own talk, and deleting.
  c = claude(); api = open(1, c); id = await start(api); await until(api, id, over);
  const [mine, theirs] = (await api(`/runs/${id}/say`, { person: 0, parent: null, text: "More please" })).data;
  const said = (await api(`/runs/${id}/feedback`, { node: theirs.id })).data; assert(said.worked && said.node === mine.id);
  assert.equal((await api(`/runs/${id}/feedback`, { node: 1 })).status, 409);
  await api(`/runs/${id}/delete`, {}); assert.equal((await api("/runs/" + id)).status, 404); assert(!saved["conversation-multiverse"].includes(id));
  console.log("ok"); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


ACCOUNT_CHECK = CHECK.split("const saved = {};")[0] + r"""
// The person's Claude account: one store, seen by several devices. It answers late, and can fail.
const account = () => {
  const docs = new Map(), seen = new Set(), a = { docs, down: false, writes: 0, snapshots: true };
  const snap = (extra = [], fromCache = false) => ({ metadata: { fromCache }, docs: [...docs, ...extra].map(([id, x]) => ({ id, exists: true, data: () => x, metadata: { hasPendingWrites: extra.some(([y]) => y === id) } })) });
  a.tell = (...x) => { for (const f of seen) f(snap(...x)); };
  const write = async (id, change) => {
    a.writes++;
    if (!a.down) change(); else a.tell([[id, {}]]);  // a page sees its own write at once, before it is known to have arrived
    await tick();
    if (a.down) { a.tell(); throw { code: a.down }; }
    a.tell();
  };
  const collection = (path) => (assert.equal(path, "data/users/me"), {
    onSnapshot: (f) => { if (a.cached) f(snap([], true)); if (a.snapshots) setTimeout(() => { seen.add(f); f(snap()); }, 5); return () => seen.delete(f); },
    doc: (id) => ({ set: (x) => { assert(!("kept" in x)); return write(id, () => docs.set(id, structuredClone(x))); }, delete: () => write(id, () => docs.delete(id)) }),
  });
  a.claude = { use: async (name) => ({ db: { collection }, user: { id: async () => "me" } })[name] ?? null };
  return a;
};
const tick = (ms = 3) => new Promise((r) => setTimeout(r, ms));
const device = (saved, claude) => {
  const c = vm.createContext({ PACE: 0, claude, setTimeout, console: { ...console, warn: () => {} }, structuredClone, Response, AbortController, Event: class { constructor(type) { this.type = type; } }, told: [], fetch: () => assert.fail("went online"),
    amount: (x, unit) => x + unit, localStorage: { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { if (v.length > (saved.room ?? Infinity)) throw new Error("full"); saved[k] = v; } } });
  c.dispatchEvent = (e) => c.told.push(e.type);
  for (const f of files) vm.runInContext(f, c);
  const api = async (path, body) => { const r = await c.fetch("/api" + path, body && { body: JSON.stringify(body) }); return { status: r.status, data: await r.json() }; };
  return Object.assign(api, { told: c.told, ids: async () => (await api("/runs")).data.map((r) => r.id), kept: async () => (await api("/config")).data.kept });
};
const finish = async (api, id) => { while ((await api("/runs/" + id)).data.status === "running") await tick(1); await tick(10); };
const base = { you: "me", them: "you", goal: "more", facts: [], rounds: 0, money: { unit: "%", today: 0, target: 20 } };
const start = async (api, body = {}) => (await api("/runs", { ...base, ...body })).data.id;
(async () => {
  // Kept in the account, so another device, or this one after it forgot everything, has it too.
  const a = account(), phone = {}, laptop = {};
  let api = device(phone, a.claude);
  assert.equal(await api.kept(), null, "said where before it knew");
  const id = await start(api); await finish(api, id);
  assert.equal(await api.kept(), "account"); assert(api.told.includes("rehearsals")); assert.equal(a.docs.get(id).status, "done");
  let other = device(laptop, a.claude);
  assert.equal((await other("/runs/" + id)).data.status, "done", "it should wait for the account before giving up");
  const [, theirs] = (await other(`/runs/${id}/say`, { person: 0, parent: null, text: "Could we do 1%?" })).data; await tick(10);
  assert.equal((await api("/runs/" + id)).data.nodes.at(-1).say, theirs.say, "the first device should follow");
  assert.equal((await api("/runs")).data[0].tries, 1);

  // Deleted on one, gone on the other, even if that one was closed.
  const second = await start(api, { goal: "other" }); await finish(api, second); await finish(other, second);
  assert.equal((await other(`/runs/${id}/delete`, {})).status, 200); await tick(10);
  assert.deepEqual(await api.ids(), [second]); assert(!a.docs.has(id));
  const closed = { ...phone }; await other(`/runs/${second}/delete`, {}); await tick(10);
  api = device(closed, a.claude); await tick(20); assert.deepEqual(await api.ids(), []);

  // The account fails: nothing is lost here, a deletion says so, and it all goes along the next time.
  a.down = "unavailable";
  const third = await start(api, { goal: "third" }); await finish(api, third); assert.deepEqual(await api.ids(), [third], "a failed save lost the only copy"); assert(!a.docs.has(third));
  a.down = false; api = device(closed, a.claude); await tick(30); assert(a.docs.has(third)); assert.deepEqual(await api.ids(), [third]);
  a.down = "unavailable"; const no = await api(`/runs/${third}/delete`, {}); assert(no.status === 502 && /Claude account/.test(no.data.detail)); assert.deepEqual(await api.ids(), [third]);
  await api(`/runs/${third}/say`, { person: 0, parent: null, text: "Hi" }); await tick(10); a.down = false;
  api = device(closed, a.claude); await tick(30); assert.equal(a.docs.get(third).nodes.at(-1).round, -1, "the newer copy here should win");
  const writes = a.writes; api = device(closed, a.claude); await tick(30); assert.equal(a.writes, writes, "opening the page wrote something that was there already");

  // An old copy from an earlier visit proves nothing.
  a.docs.delete(third); a.cached = true; a.snapshots = false; api = device(closed, a.claude); await tick(20); assert.deepEqual(await api.ids(), [third]);

  // Someone the page was shared with, who may look but not save: nothing is promised, tried again and again, or lost.
  const b = account(), guest = {}; b.down = "invalid_argument"; api = device(guest, b.claude); await tick(20); assert.equal(await api.kept(), "account");
  const mine = await start(api); await finish(api, mine); await tick(20); assert.equal(await api.kept(), "browser"); assert.deepEqual(await api.ids(), [mine]);
  const tried = b.writes; await api(`/runs/${mine}/say`, { person: 0, parent: null, text: "Hi" }); await tick(10); assert.equal(b.writes, tried); assert.equal((await api(`/runs/${mine}/delete`, {})).status, 200);

  // No account here, or no room left in the browser: it still works.
  const alone = { room: 60000 }; api = device(alone, undefined); await tick(); assert.equal(await api.kept(), "browser");
  const many = []; for (let i = 0; i < 6; i++) { many.unshift(await start(api, { goal: "g" + i })); await finish(api, many[0]); }
  assert.deepEqual(await api.ids(), many); const left = JSON.parse(alone["conversation-multiverse"]).map((r) => r.id); assert(left.length && left.length < 6 && left[0] === many[0], "the newest should be the ones that fit");
  console.log("ok"); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


PRACTICE_CHECK = CHECK.split("(async () => {")[0] + r"""
const rent = { ...base, money: { unit: "$", today: 2000, target: 1700 } }, raise = { ...base, money: { unit: "%", today: 0, target: 20 } };
const start = async (api, body) => (await api("/runs", body)).data.id, goals = async (api) => (await api("/runs")).data.map((r) => r.goal);
(async () => {
  // Practice only: people at once, nothing played, and going again adds to the same one.
  let api = open(), id = await start(api, { ...raise, practice: true }), v = (await api("/runs/" + id)).data;
  assert(v.status === "done" && v.practice && v.people.length === 3 && !v.nodes.length && !v.playbook && !v.can_continue);
  assert.equal(await start(api, { ...raise, practice: true }), id); assert.notEqual(await start(api, { ...rent, practice: true }), id);

  // The other person hears the number you ask for, not every number you mention.
  const rented = await start(api, { ...rent, practice: true });
  saved["conversation-multiverse"] = JSON.stringify(JSON.parse(saved["conversation-multiverse"]).map((r) => { r.people[2].lim = r.id === id ? 100 : 1000; return r; })); api = open();
  const answer = async (text, run = id) => (await api(`/runs/${run}/say`, { person: 2, parent: null, text })).data[1];
  for (const text of ["Could we do 2%? I have been here 5 years.", "2 percent, because I led 30 projects", "Over 5 years I earned it: 2 %"]) { const t = await answer(text); assert(t.status === "agreed" && t.value === 2, `${text} -> ${t.say}`); }
  const over_ = await answer("I'd like 90% because I led 3 projects"); assert(over_.status === "open" && over_.offer < 90);
  assert.equal((await answer("Just 3 please")).value, 3);
  assert.equal((await answer("$1,990 a month, down from 2000 and not 1700", rented)).value, 1990);

  // A hint is a line of yours, for the start and for later.
  assert((await api(`/runs/${id}/hint`, { person: 0, parent: null })).data.say.length > 5); assert((await api(`/runs/${id}/hint`, { person: 2, parent: over_.id })).data.say.length > 5);
  assert.equal((await api(`/runs/${id}/hint`, { person: 7, parent: null })).status, 409); assert.equal((await api(`/runs/${id}/hint`, { person: 0, parent: over_.id })).status, 409);

  // Thirty quick ones don't push out a rehearsal that Claude played.
  saved["conversation-multiverse"] = JSON.stringify([{ ...(JSON.parse(saved["conversation-multiverse"])[0]), id: "r0000000a1", ai: true, situation: { ...raise, goal: "REAL" } }]); api = open();
  for (let i = 0; i < 35; i++) await start(api, { ...raise, goal: "quick " + i, practice: true });
  const left = await goals(api); assert.equal(left.length, 30); assert(left.includes("REAL") && left.includes("quick 34") && !left.includes("quick 3"));

  // With Claude: hints and feedback. Neither may give away what the other person hides, and feedback is still there after a reload.
  const asked = [], answers = [], sample = { json: async (x) => { asked.push(x); const a = answers.shift(); if (a.code) throw a; return a; } }, claude = { use: async (n) => (n === "sample" ? sample : null) };
  api = open(1, claude); id = await start(api, { ...raise, goal: "GOAL-TEXT", practice: true }); assert.equal(asked.length, 0);
  answers.push([{ tactic: "x", say: "Open like this.", offer: null }]); assert.equal((await api(`/runs/${id}/hint`, { person: 0, parent: null })).data.say, "Open like this.");
  answers.push({ say: "Why?", offer: null, action: "talk" }); const them = (await api(`/runs/${id}/say`, { person: 0, parent: null, text: "More please" })).data[1];
  answers.push([{ id: "1", tactic: "x", say: "Because I led it.", offer: null, action: "talk" }]); assert.equal((await api(`/runs/${id}/hint`, { person: 0, parent: them.id })).data.say, "Because I led it.");
  const { secret } = (await api("/runs/" + id)).data.people[0]; assert(asked.at(-1).includes("GOAL-TEXT") && !asked.at(-1).includes(secret.pressure) && !asked[0].includes(secret.pressure), "a hint gave away a secret");
  answers.push([{ nonsense: 1 }]); assert.equal((await api(`/runs/${id}/hint`, { person: 0, parent: them.id })).status, 502);
  answers.push({ worked: "Clear.", change: "No reason.", turn: 0, say: "Try this." }); const said = (await api(`/runs/${id}/feedback`, { node: them.id })).data;
  api = open(1, claude); assert.deepEqual((await api("/runs/" + id)).data.nodes.at(-1).feedback, said);
  console.log("ok"); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


VOICE_CHECK = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const code = fs.readFileSync(process.argv.at(-1), "utf8") + "\n;globalThis.Voice = Voice;", soon = () => new Promise((r) => setTimeout(r, 5));
const open = async (caps = {}, own) => {
  const saved = {}, c = vm.createContext({ setTimeout, console, Event: class { constructor(type) { this.type = type; } }, dispatchEvent: () => { c.changes++; }, changes: 0,
    localStorage: { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; } }, claude: { use: async (n) => caps[n] ?? null },
    speechSynthesis: own, SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } } });
  vm.runInContext(code, c); await soon(); return c;
};
const speaker = () => {  // a new reading replaces the last one, as in the real one
  const t = { asked: [], stops: 0, speak: (lines) => { t.now?.no({ code: "stopped" }); t.asked.push(lines); return new Promise((ok, no) => { t.now = { ok, no }; }); }, stop: async () => { t.stops++; t.now?.no({ code: "stopped" }); } };
  return t;
};
const microphone = (start = async () => {}) => {
  const on = {}, d = { on, stops: 0, start, stop: async () => { d.stops++; on.final?.({ text: "last words" }); on.state({ state: "idle", reason: "stopped" }); } };
  for (const [name, key] of [["onPartial", "partial"], ["onFinal", "final"], ["onState", "state"]]) d[name] = (f) => { on[key] = f; };
  return d;
};
const lines = [{ you: true, person: 1, say: "Hi" }, { you: false, person: 1, say: "Hello" }], box = (value = "") => ({ value, maxLength: 2000, readOnly: false });
(async () => {
  // Nothing on offer: no controls, and nothing breaks.
  let { Voice: v } = await open(); assert(!v.canRead && !v.canListen); v.stop(); v.warmUp();

  // Claude's voice: one per side, stoppable, and a second reading takes over without an error.
  let tts = speaker(); v = (await open({ tts })).Voice; assert(v.canRead);
  let first = v.read(lines); assert(v.reading); assert.equal(new Set(tts.asked[0].map((x) => x.voice)).size, 2);
  const second = v.read(lines.slice(1)); await first; assert(v.reading); tts.now.ok(); await second; assert(!v.reading);
  first = v.read(lines); v.hush(); await first; assert(!v.reading && tts.stops === 1);
  first = v.read(lines); tts.now.no({ code: "rate_limited" }); await assert.rejects(first, /limit/); assert(!v.reading && v.canRead);
  first = v.read(lines); tts.now.no({ code: "not_granted" }); await first; assert(!v.canRead, "turned off, so not offered again");

  // The browser's own voice, when Claude's isn't there.
  const queue = [], own = { getVoices: () => [{}], speak: (x) => queue.push(x), cancel: () => queue.splice(0).forEach((x) => x.onerror?.({ error: "canceled" })) };
  v = (await open({}, own)).Voice; assert(v.canRead);
  first = v.read(lines); assert.deepEqual(queue.map((x) => x.text), ["Hi", "Hello"]); assert.notEqual(queue[0].pitch, queue[1].pitch); queue.at(-1).onend(); await first; assert(!v.reading);
  first = v.read(lines); v.hush(); await first; assert(!v.reading); first = v.read(lines); queue[0].onerror({ error: "synthesis-failed" }); await assert.rejects(first, /didn't work/);
  assert(!v.aloud); v.aloud = true; queue.length = 0; v.warmUp(); assert.equal(queue.length, 1);

  // Speaking: guesses are replaced, settled words are kept, and typed words stay in front.
  let mic = microphone(); tts = speaker(); v = (await open({ dictation: mic, tts })).Voice; assert(v.canListen);
  let b = box("Well,"); first = v.read(lines); await v.listen(b); await first; assert(v.listening && !v.reading && b.readOnly, "it doesn't listen to its own voice");
  mic.on.partial({ text: "I wood" }); assert.equal(b.value, "Well, I wood"); mic.on.final({ text: "I would like" }); mic.on.partial({ text: "a raze" }); assert.equal(b.value, "Well, I would like a raze");
  await v.finish(); assert.equal(b.value, "Well, I would like last words"); assert(!v.listening && !b.readOnly);
  mic.on.final({ text: "late" }); assert.equal(b.value, "Well, I would like last words");
  await v.listen(b); mic.on.state({ state: "idle", reason: "hidden" }); assert(!v.listening && !b.readOnly);  // ended from outside
  await v.listen(b); first = v.read(lines); await soon(); assert(!v.listening && v.reading, "reading aloud stops the microphone first");

  // Saying no hides it for good, closing the question doesn't, and a fault is explained. The box is never left locked.
  for (const [code, stays, error] of [["not_granted", false], ["dismissed", true], ["upstream_error", true, /microphone/]]) {
    v = (await open({ dictation: microphone(async () => { throw { code }; }) })).Voice; b = box("kept");
    if (error) await assert.rejects(v.listen(b), error); else await v.listen(b);
    assert.equal(v.canListen, stays); assert(!b.readOnly && !v.listening && b.value === "kept");
  }
  console.log("ok"); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


NUMBERS = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"), c = vm.createContext({ console, navigator: {} });
vm.runInContext(fs.readFileSync(process.argv.at(-1), "utf8") + "\n;globalThis.Ears = Ears;", c);
for (const [said, digits, unit] of [["I was thinking of twelve percent.", "I was thinking of 12 percent."], ["seven per cent", "7 per cent"], ["Sixty-five thousand, or a hundred and five thousand?", "65000, or 105000?"],
  ["Twenty five hundred dollars", "2500 dollars"], ["one million two hundred thousand", "1200000"], ["Five days", "5 days", " days"],
  ["I took on two more projects, and no one else did.", "I took on two more projects, and no one else did."], ["someone, often", "someone, often"]]) assert.equal(c.Ears.digits(said, unit), digits);
assert(!c.Ears.possible && /Safari or Chrome/.test(c.Ears.blocked));  // nothing to listen with here, and it says what to do
console.log("ok");
"""

# The worker with stand-in models: a frame is a voice if it is loud, and its loudness says which word it holds.
WORKER_CHECK = r"""
import assert from "node:assert"; import fs from "node:fs"; import { pathToFileURL } from "node:url"; import path from "node:path";
const dir = process.argv.at(-1), told = [];
globalThis.postMessage = (x) => { if (!x.loaded) told.push(x); };
globalThis.fetch = async (url) => new Response(fs.readFileSync(url));
globalThis.onmessage = null;
fs.writeFileSync(path.join(dir, "ort.wasm.min.mjs"), `
  export const env = { wasm: {} };
  export class Tensor { constructor(type, data) { this.data = data; } }
  let word;
  export const InferenceSession = { create: async (b) => ({ inputNames: [], run: async (x) =>
    b[0] === 1 ? { stateN: 0, output: { data: [Math.max(...x.input.data) > 0 ? 1 : 0] } }
    : b[0] === 2 ? (word = Math.round(x.input_values.data.reduce((a, b) => Math.max(a, b)) * 10), { last_hidden_state: 0 })
    : { logits: { data: [0, 0, word < 3 ? 1 : 0, ...[3, 4, 5].map((i) => (i === word ? 1 : 0))] } } }) };`);
for (const [i, name] of ["vad", "encoder", "decoder"].entries()) fs.writeFileSync(path.join(dir, name + ".json"), JSON.stringify([btoa(String.fromCharCode(i + 1))]));
fs.writeFileSync(path.join(dir, "words.json"), JSON.stringify(["", "", "", "▁yes", "▁no", "▁and"]));
fs.writeFileSync(path.join(dir, "ort-wasm-simd-threaded.wasm"), "x");
await import(pathToFileURL(path.join(dir, "worker.mjs")));
let turn = 0;
/** Plays [milliseconds, word] stretches and returns what the worker said about them. */
const play = async (...parts) => {
  told.length = 0;
  onmessage({ data: { fresh: ++turn } });
  for (const [ms, word] of parts) for (let i = 0; i < ms / 32; i++) onmessage({ data: new Float32Array(512).fill(word / 10) });
  await new Promise((r) => setTimeout(r, 60));
  assert(told.every((x) => x.turn === turn || x.ready), JSON.stringify(told.find((x) => x.failed)));
  return told.filter((x) => x.said !== undefined).map((x) => x.said);
};
const first = (said) => said?.split(" ")[0];
await new Promise((r) => setTimeout(r, 60));
assert(told.at(-1).ready);
let said = await play([320, 0], [500, 3], [1600, 0]);
assert.equal(said.length, 1); assert.equal(first(said[0]), "yes"); assert(told[0].talking && told[1].heard);
said = await play([500, 3], [800, 0], [500, 4], [1600, 0]);  // a pause for thought is not the end
assert.equal(said.length, 1); assert(/^yes.* no/.test(said[0]), said[0]);
assert.equal((await play([500, 3], [1200, 0])).length, 0);   // not finished yet
assert.equal((await play([500, 5], [2400, 0])).length, 0);   // nobody ends on "and"
said = await play([500, 5], [2400, 0], [500, 4], [1600, 0]);
assert.equal(said.length, 1); assert(/^and.* no/.test(said[0]), said[0]);
assert.equal((await play([500, 5], [3300, 0])).length, 1);   // or they do, after all
assert.equal((await play([64, 3], [2000, 0])).length, 0);    // a click
assert.deepEqual(await play([600, 1], [1600, 0]), [""]);     // a voice, but no words: worth asking again
assert.equal((await play([3000, 0])).length, 0);             // silence
said = await play([25000, 3], [1600, 0]);                    // someone who never pauses
assert.equal(said.length, 1); assert.equal(told.filter((x) => x.heard).length, 2);
console.log("ok");
process.exit(0);
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_spoken_numbers():
    done = subprocess.run(["node", "-e", NUMBERS, str(PHONE / "ears" / "page.js")], capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "ok", done.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_listening(tmp_path):
    (tmp_path / "worker.mjs").write_text((PHONE / "ears" / "worker.js").read_text())
    (tmp_path / "check.mjs").write_text(WORKER_CHECK)
    done = subprocess.run(["node", str(tmp_path / "check.mjs"), str(tmp_path)], capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "ok", done.stderr


def test_page_listens_only_with_the_model_beside_it(tmp_path):
    page = tmp_path / "page.html"
    for model in (False, True):
        if model:
            (tmp_path / "ears").mkdir()
            (tmp_path / "ears" / "worker.js").touch()
        subprocess.run([sys.executable, str(PHONE / "build.py"), str(page)], check=True)
        assert ("const Ears" in page.read_text()) == model
    assert page.read_text().index('id="talk-now"') < page.read_text().index('id="form"')  # the first thing to tap


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_voice():
    voice = PHONE.parent / "multiverse" / "static" / "voice.js"
    done = subprocess.run(["node", "-e", VOICE_CHECK, str(voice)], capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "ok", done.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
@pytest.mark.parametrize("check", [CHECK, AI_CHECK, PRACTICE_CHECK, ACCOUNT_CHECK], ids=["demo", "claude", "practice", "account"])
def test_the_page_works_without_a_server(check):
    done = subprocess.run(["node", "-e", check, str(PHONE / "prompts.js"), str(PHONE / "local.js")], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "ok", done.stderr


def test_the_built_page_needs_nothing_from_outside(tmp_path):
    out = tmp_path / "demo.html"
    subprocess.run([sys.executable, str(PHONE / "build.py"), str(out)], check=True)
    page = out.read_text()
    assert page.startswith("<!doctype html>") and "/static/" not in page and "ANTHROPIC_API_KEY</code>" not in page
    assert not re.search(r"""(src|href)=["'](?!#)""", page)
