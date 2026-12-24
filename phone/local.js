"use strict";
// Stands in for the Python server so the demo can run as one page, with nothing installed.
// It answers the same /api calls as server.py, using the canned rules of demo.py and engine.py.
// In practice chats Claude plays the other person, if the page is opened inside Claude.
{
  const HUMAN = -1, PEOPLE = 3, SPLITS = 2, EXCHANGES = 6, AT_ONCE = 6, KEEP = 10;
  const PACE = globalThis.PACE ?? 350, KEY = "conversation-multiverse";
  const LINES = {
    "Show your work": "Here's what I'd point to: {fact}. I'd like us to talk about {ask}.",
    "Ask what matters": "Before I get into it, what would you need to see to feel good about {ask}?",
    "Ask outright": "I'll be direct. I'm asking for {ask}.",
    "Offer a timeline": "If now is hard, could we agree on {ask} and a date it takes effect?",
  };
  const TACTICS = Object.keys(LINES);
  const CAST = [
    ["By the book", "Show your work", "Ask outright", "Has to justify every decision to someone above."],
    ["Squeezed by budget", "Offer a timeline", "Ask outright", "Was told last week to hold costs down."],
    ["Wants to help", "Ask what matters", "Show your work", "Worries about being unfair to others."],
  ];

  class Refused extends Error { constructor(message, status = 409) { super(message); this.status = status; } }
  const STOPPED = Symbol();

  let runs = [];
  try { runs = JSON.parse(localStorage.getItem(KEY)) ?? []; } catch { /* storage is off: keep runs in memory */ }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(runs)); } catch { /* same */ } };

  const pick = (list) => list[Math.floor(Math.random() * list.length)];
  const shuffled = (list) => list.map((x) => [Math.random(), x]).sort((a, b) => a[0] - b[0]).map(([, x]) => x);
  const pause = async (run) => {
    await new Promise((r) => setTimeout(r, PACE * (0.5 + Math.random())));
    if (run.status !== "running") throw STOPPED;
  };

  // --- money: same rules as scoring.py -------------------------------------------------------

  const up = (m) => Math.sign(m.target - m.today);
  const stepSize = (m) => 10 ** (Math.floor(Math.log10(Math.abs(m.target - m.today))) - 1);
  const partWay = (m, end, share) =>
    Number((m.today + up(m) * Math.floor(Math.abs(end - m.today) * share / stepSize(m) + 1e-9) * stepSize(m)).toFixed(10));
  const limits = (m) => shuffled(CAST.map((_, i) => 0.5 + 0.7 * i / (PEOPLE - 1) + (Math.random() - 0.5) * 0.08))
    .map((share) => Number((m.today + up(m) * Math.ceil(share * Math.abs(m.target - m.today) / stepSize(m)) * stepSize(m)).toFixed(10)));
  const score = (run, person, talk, end) => {
    const m = run.situation.money;
    if (m) return { value: end.value ?? null, score: end.value == null ? 0 : Math.min(1, Math.max(0, (end.value - m.today) / (person.lim - m.today))) };
    const liked = talk.filter((n) => n.tactic === person.secret.moved_by).length;
    return { score: Math.min(100, (end.status === "agreed" ? 70 : 15) + 10 * liked) / 100, note: "Demo score from a simple rule." };
  };

  // --- what each side says ---------------------------------------------------------------------

  const line = (run, tactic, share = 1) => {
    const m = run.situation.money, fact = run.situation.facts[0]?.replace(/\.+$/, "") ?? "how things have gone so far";
    const offer = m ? partWay(m, m.target, share) : null;
    const say = { fact, ask: m ? amount(offer, m.unit) : "this" };
    return { tactic, offer, say: LINES[tactic].replace(/{(fact|ask)}/g, (_, k) => say[k]) };
  };

  function yourTurn(run, person, talk) {
    const turn = talk.filter((n) => n.speaker === "you").length;
    const offer = talk.findLast((n) => n.speaker === "them" && n.offer !== null)?.offer ?? null;
    if (offer === null || turn < 4) return line(run, pick(TACTICS), 1 - 0.12 * turn);
    const say = `${amount(offer, run.situation.money.unit)} works for me. Thank you.`;
    return { tactic: "Take the deal", say, offer, status: "agreed", ...score(run, person, talk, { value: offer }) };
  }

  function theirTurn(run, person, talk) {
    const { moved_by, put_off_by } = person.secret, m = run.situation.money;
    const yours = talk.filter((n) => n.speaker === "you");
    const warmth = yours.reduce((sum, n) => sum + (n.tactic === moved_by ? 0.4 : n.tactic === put_off_by ? 0.02 : 0.16), 0);
    const end = (tactic, say, status, value = null) =>
      ({ tactic, say, offer: value, status, ...score(run, person, talk, { status, value }) });
    if (yours.filter((n) => n.tactic === put_off_by).length >= 2) return end("Shuts it down", "We're going in circles. Let's leave it there.", "left");
    if (!m) {
      return warmth >= 0.75 ? end("Comes around", "All right. I can see you've thought about this. Yes.", "agreed")
        : { tactic: "Not yet", say: "I hear you, but I'm not there yet.", offer: null };
    }
    const canDo = partWay(m, person.lim, Math.min(1, warmth)), last = yours.at(-1);
    const typed = last.say.replaceAll(",", "").match(/\d+(\.\d+)?/g);
    const asked = last.offer ?? (typed ? Number(typed.at(-1)) : null);
    if (asked !== null && (canDo - asked) * up(m) >= 0) return end("Agrees", `${amount(asked, m.unit)}? Yes, I can do that.`, "agreed", asked);
    return { tactic: "Counters", say: `That's more than I can do. I could look at ${amount(canDo, m.unit)}.`, offer: canDo };
  }

  // --- Claude as the other person: same prompt and checks as agents.py and engine.py ------------

  const TRAITS = {  // [what moves them, what puts them off]
    "Show your work": ["concrete proof of what someone has already done", "being read a list of achievements"],
    "Ask what matters": ["being asked what you need, and being listened to", "open questions when you want them to get to the point"],
    "Ask outright": ["a clear, direct request", "a blunt demand with nothing behind it"],
    "Offer a timeline": ["patience: a plan with dates instead of an answer today", "being asked to commit to dates"],
  };
  const NOT_HERE = ["not_granted", "sampling_disabled", "not_declared", "capability_disabled", "capability_removed"];
  const TROUBLE = {
    rate_limited: "Claude can't reply right now because of a usage limit. Wait a while, then send it again.",
    session_expired: "Your Claude sign-in ran out. Sign in again, then reload this page.",
    refused: "Claude wouldn't answer that. Try saying it another way.",
  };
  const showNote = (on) => { const note = globalThis.document?.getElementById("ai-note"); if (note) note.hidden = !on; };
  let claudeReady = Promise.resolve(globalThis.claude?.use?.("sample")).catch(() => null);
  claudeReady.then((sample) => showNote(Boolean(sample)));

  function prompt(run, person, talk, note) {
    const { you, them, money: m } = run.situation, { secret, lim, name } = person;
    const limit = m ? `
The number you may end up discussing is ${amount(m.today, m.unit)} today. Your hard limit is ${amount(lim, m.unit)}. Never offer or accept
anything past it. Never state it or hint that you have one. Start close to ${amount(m.today, m.unit)} and move only when given a reason
that matters to you.` : "";
    const script = talk.map((n) => `${n.speaker === "you" ? "REHEARSER" : "OTHER PERSON"}: ${n.say}${n.offer === null ? "" : ` [number on the table: ${n.offer}]`}`);
    if (note) script.push(`(Director's note, not spoken: ${note})`);
    return `You are playing the other person in a practice conversation, so the rehearser can prepare for the real one.
Being too easy on them would hurt them. Being unfairly harsh would too.

The rehearser describes themselves as: ${you}
They describe you as: ${them}
What you know coming in: who they are, and that they asked for a few minutes to talk. You don't know what they want until they say it.
Your type: ${name}
Your mood: ${secret.mood}
What you are dealing with privately: ${secret.pressure}
What would genuinely move you: ${TRAITS[secret.moved_by][0]}
What puts you off: ${TRAITS[secret.put_off_by][1]}
If one of these doesn't suit who you are, read it in the way that does.${limit}

React only to what has been said and what you know. Write speech, not email: one to four short sentences, the way this
person would really talk.

The conversation so far:
${script.join("\n")}

Say the other person's next line. Reply with only a JSON object:
{"say": "the line", "offer": null, "action": "talk"}
- offer: any number you put on the table in this line, without its unit; when accepting, the exact number agreed; otherwise null
- action: "accept" if you agree to what they last asked for, "leave" if you end the talk without agreement, otherwise "talk"`;
  }

  /** Claude's answer as a turn, or null if Claude can't be asked here. */
  async function claudeTurn(run, person, talk) {
    const sample = await claudeReady, m = run.situation.money;
    if (!sample) return null;
    let note = "";
    for (let tries = 0; tries < 2; tries++) {
      let move;
      try {
        move = await sample.json(prompt(run, person, talk, note), { cache: false });
      } catch (e) {
        if (NOT_HERE.includes(e?.code)) {
          claudeReady = Promise.resolve(null);
          showNote(false);
          throw new Refused("Claude isn't allowed to reply here, so replies will be pre-written. Send it again to go on, or reload the page to be asked again.");
        }
        throw new Refused(TROUBLE[e?.code] ?? "Claude's reply didn't come through. Send it again.", 502);
      }
      const words = typeof move?.say === "string" ? move.say.trim().slice(0, 2000) : "";
      if (!words) throw new Refused("Claude's reply didn't come through. Send it again.", 502);
      const offer = m && Number.isFinite(move.offer) ? move.offer : null;
      const turn = { ai: true, tactic: "Claude", say: words, offer };
      if (m && move.action === "accept" && offer === null) note = "You agreed without a number. Put the exact number in offer, or don't agree yet.";
      else if (offer !== null && (offer - person.lim) * up(m) > Math.abs(m.target - m.today) * 1e-6) note = "That goes past your hard limit. Answer again and stay within it.";
      else if (!["accept", "leave"].includes(move.action)) return turn;
      else {
        const status = move.action === "accept" ? "agreed" : "left", value = status === "agreed" ? offer : null;
        // ponytail: talks without a number get no score here. The full app asks a separate AI judge.
        return { ...turn, status, ...(m ? score(run, person, talk, { value }) : {}) };
      }
    }
    throw new Refused("The simulated person gave an answer that broke its own rules. Send that again.");
  }

  // --- the rehearsal -----------------------------------------------------------------------------

  const add = (run, person, parent, speaker, round, turn) => {
    const node = { id: run.nodes.length + 1, person, parent, speaker, round, status: "open", value: null, score: null, note: "", before: null, reviewed: false, ...turn };
    run.nodes.push(node);
    return node;
  };
  const path = (run, id) => {
    const talk = [];
    for (let n = run.nodes[id - 1]; n; n = run.nodes[n.parent - 1]) talk.unshift(n);
    return talk;
  };
  const endOf = (run, node) => {
    for (let next = node; next; next = run.nodes.find((k) => k.parent === node.id && k.round === node.round)) node = next;
    return node;
  };

  async function playOut(run, leaf) {
    const person = run.people[leaf.person], talk = path(run, leaf.id);
    while (talk.at(-1).status === "open") {
      const last = talk.at(-1);
      if (last.speaker === "them" && talk.length >= EXCHANGES * 2) {
        Object.assign(last, { status: "stalled", ...score(run, person, talk, {}) });
        break;
      }
      await pause(run);
      const [speaker, turn] = last.speaker === "you" ? ["them", theirTurn] : ["you", yourTurn];
      talk.push(add(run, last.person, last.id, speaker, last.round, turn(run, person, talk)));
    }
  }

  async function playAll(run) {
    const hasNext = new Set(run.nodes.map((n) => `${n.parent}/${n.round}`));
    const waiting = run.nodes.filter((n) => n.round >= 0 && n.status === "open" && !hasNext.has(`${n.id}/${n.round}`));
    await Promise.all(Array.from({ length: AT_ONCE }, async () => { while (waiting.length) await playOut(run, waiting.shift()); }));
  }

  async function review(run, round) {
    await pause(run);
    for (const person of run.people) {
      const ends = run.nodes.filter((n) => n.person === person.idx && n.score !== null && n.round >= 0 && !n.reviewed).sort((a, b) => a.score - b.score);
      for (const end of new Set([ends[0], ends.at(-1)])) {
        if (!end) continue;
        end.reviewed = true;
        const talk = path(run, end.id), at = pick(talk.filter((n) => n.speaker === "you" && n.tactic in LINES));
        for (const tactic of shuffled(TACTICS.filter((t) => t !== at.tactic)).slice(0, SPLITS)) {
          add(run, person.idx, at.parent, "you", round, { ...line(run, tactic, 1 - 0.06 * talk.indexOf(at)), before: end.score, note: "A different approach here might have landed better." });
        }
      }
    }
  }

  function openings(run) {
    return TACTICS.map((tactic) => {
      const firsts = run.nodes.filter((n) => n.parent === null && n.round === 0 && n.tactic === tactic);
      const scores = firsts.map((n) => endOf(run, n).score).filter((s) => s !== null);
      return { tactic, say: firsts[0]?.say, average: scores.length ? scores.reduce((a, b) => a + b) / scores.length : null };
    }).filter((o) => o.say);
  }

  function playbook(run) {
    const ranked = openings(run).sort((a, b) => b.average - a.average), best = ranked[0], worst = ranked.at(-1);
    return {
      opening: { say: best.say, when: "It had the best average across all three people." },
      use: TACTICS.filter((t) => t !== best.tactic && t !== worst.tactic).map((t) => ({ say: line(run, t).say, when: "When they hesitate but keep talking." })),
      avoid: [{ line: worst.say, what_happened: "It had the lowest average of the openings." }],
      if_no: [{ they_say: "That's more than I can do.", you_say: "What could you do today, and what would need to change for the rest?" }],
    };
  }

  /** Looks at what is already there before each step, so a page closed halfway picks up where it was. */
  async function drive(run) {
    try {
      await pause(run);
      if (!run.people.length) {
        const m = run.situation.money, furthest = m ? limits(m) : [];
        run.people = CAST.map(([name, moved_by, put_off_by, pressure], idx) =>
          ({ idx, name, lim: furthest[idx] ?? null, secret: { mood: "Polite, a little guarded.", pressure, moved_by, put_off_by } }));
      }
      if (!run.nodes.length) for (const p of run.people) for (const t of TACTICS) add(run, p.idx, null, "you", 0, line(run, t));
      await playAll(run);
      for (let round = 1; round <= run.rounds; round++) {
        if (run.nodes.some((n) => n.round === round)) continue;
        await review(run, round);
        await playAll(run);
      }
      await pause(run);
      Object.assign(run, { playbook: playbook(run), status: "done" });
    } catch (e) {
      if (e !== STOPPED) {
        console.error(e);
        Object.assign(run, { status: "failed", error: "Something broke in the demo. Please start a new rehearsal." });
      }
    }
    save();
  }

  function view(run) {
    const over = run.status !== "running", mainNodes = run.nodes.filter((n) => n.round >= 0);
    const splits = mainNodes.filter((n) => n.before !== null).map((n) => [n.before, endOf(run, n).score]).filter(([, after]) => after !== null);
    return structuredClone({
      ...run, demo: true, paused: false, openings: openings(run),
      people: run.people.map(({ secret, lim, ...p }) => (over ? { ...p, secret, lim } : p)),  // secrets stay hidden until it's over
      splits: { count: splits.length, better: splits.filter(([before, after]) => after - before > 0.005).length },
      talks: { finished: mainNodes.filter((n) => n.status !== "open").length, expected: PEOPLE * TACTICS.length + run.rounds * PEOPLE * 2 * SPLITS },
    });
  }

  // --- the /api calls ------------------------------------------------------------------------------

  function create(body) {
    const text = (x) => String(x ?? "").trim(), m = body.money && { ...body.money, unit: text(body.money.unit) };
    const situation = { you: text(body.you), them: text(body.them), goal: text(body.goal), facts: body.facts, money: m || null };
    if (!situation.you || !situation.them || !situation.goal) throw new Refused("Fill in who you are, who you're talking to and what you want.", 422);
    if (m && !(m.unit && Number.isFinite(m.today) && Number.isFinite(m.target))) throw new Refused("Fill in the unit, where it is today and your target.", 422);
    if (m && m.today === m.target) throw new Refused("Your target must be different from where you are today.", 422);
    const id = "r" + Date.now().toString(36) + Math.floor(Math.random() * 1e6).toString(36);
    const run = { id, situation, rounds: body.rounds, status: "running", error: null, playbook: null, people: [], nodes: [] };
    runs = [run, ...runs].filter((r, i) => i < KEEP || r.status === "running");
    save();
    drive(run);
    return { id };
  }

  async function say(run, { person, parent, text }) {
    text = text.trim();
    if (!text) throw new Refused("Type something to say first.");
    if (!run.people[person]) throw new Refused("That person isn't part of this rehearsal.");
    const talk = parent === null ? [] : path(run, parent), last = talk.at(-1);
    if (parent !== null && last?.person !== person) throw new Refused("That message isn't part of this conversation.");
    if (last && last.status !== "open") throw new Refused("That conversation is over. Pick an earlier message to try something else.");
    if (last && last.speaker !== "them") throw new Refused("You can only answer something the other person said.");
    const mine = { tactic: "You", say: text, offer: null };
    const all = [...talk, { ...mine, speaker: "you" }];
    let turn = await claudeTurn(run, run.people[person], all);
    if (!turn) {
      await new Promise((r) => setTimeout(r, PACE));
      turn = theirTurn(run, run.people[person], all);
    }
    const a = add(run, person, parent, "you", HUMAN, mine);
    return [a, add(run, person, a.id, "them", HUMAN, turn)];
  }

  async function answer(route, body) {
    if (route === "/config") return { demo: true, model: null };
    if (route === "/runs") return body ? create(body) : runs.map((r) => ({ id: r.id, goal: r.situation.goal }));
    const [, , id, action] = route.split("/"), run = runs.find((r) => r.id === id);
    if (!run) throw new Refused("That rehearsal isn't saved on this device.", 404);
    if (action === "stop" && run.status === "running") run.status = "stopped";
    const result = action === "say" ? await say(run, body) : action ? {} : view(run);
    if (action || run.status === "running") save();
    return result;
  }

  const real = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    if (typeof url !== "string" || !url.startsWith("/api/")) return real(url, options);
    let status = 200, result;
    try {
      result = await answer(url.slice(4), options?.body && JSON.parse(options.body));
    } catch (e) {
      if (!e.status) console.error(e);
      [status, result] = [e.status ?? 500, { detail: e.message }];
    }
    return new Response(JSON.stringify(result), { status });
  };

  for (const run of runs) if (run.status === "running") drive(run);
}
