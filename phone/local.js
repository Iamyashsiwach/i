"use strict";
// Stands in for the Python server so the demo can run as one page, with nothing installed.
// It answers the same /api calls as server.py. If the page is opened inside Claude, Claude plays the
// talks (prompts.js). Otherwise it uses the canned rules of demo.py.
{
  const HUMAN = -1, PEOPLE = 3, OPENINGS = 4, SPLITS = 2, AT_ONCE = 6, KEEP = 10;
  const exchanges = (run) => (run.ai ? 4 : 6);  // shorter with Claude, so a rehearsal takes fewer messages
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
  const limits = (m, n) => shuffled(Array.from({ length: n }, (_, i) => 0.5 + 0.7 * i / Math.max(n - 1, 1) + (Math.random() - 0.5) * 0.08))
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
    // A number on the wrong side of today, such as a year, isn't what you are asking for.
    const typed = (last.say.replaceAll(",", "").match(/\d+(\.\d+)?/g) ?? []).map(Number);
    const asked = last.offer ?? typed.findLast((x) => (x - m.today) * up(m) > 0) ?? null;
    if (asked !== null && (canDo - asked) * up(m) >= 0) return end("Agrees", `${amount(asked, m.unit)}? Yes, I can do that.`, "agreed", asked);
    return { tactic: "Counters", say: `That's more than I can do. I could look at ${amount(canDo, m.unit)}.`, offer: canDo };
  }

  // --- asking Claude -----------------------------------------------------------------------------

  const NOT_HERE = ["not_granted", "sampling_disabled", "not_declared", "capability_disabled", "capability_removed"];
  let hasClaude = false;
  const useClaude = (on) => {
    hasClaude = on;
    const note = globalThis.document?.getElementById("ai-note");
    if (note) note.hidden = !on;
    globalThis.dispatchEvent?.(new Event("config"));  // app.js asks for /config again
  };
  let claudeReady = Promise.resolve(globalThis.claude?.use?.("sample")).catch(() => null);
  claudeReady.then((sample) => { if (sample) useClaude(true); });

  /** `again` ends the sentence that tells the person how to retry. Nothing here retries by itself. */
  async function ask(text, again, signal) {
    const sample = await claudeReady;
    if (!sample) throw new Refused(`Claude can't be reached from here. Open this page on claude.ai or in the Claude app, signed in, then ${again}.`, 502);
    try {
      return await sample.json(text, { cache: false, ...(signal && { signal }) });
    } catch (e) {
      if (signal?.aborted) throw STOPPED;
      if (NOT_HERE.includes(e?.code)) {
        claudeReady = Promise.resolve(null);
        useClaude(false);
        throw new Refused(`This page isn't allowed to use Claude. To be asked again, reload it, then ${again}.`);
      }
      throw new Refused({
        rate_limited: `Claude can't answer right now because of a usage limit. Wait a while, then ${again}.`,
        session_expired: `Your Claude sign-in ran out. Sign in again, reload this page, then ${again}.`,
        refused: "Claude wouldn't answer that. Try putting it another way.",
      }[e?.code] ?? `Claude's answer didn't come through. Check your connection, then ${again}.`, 502);
    }
  }

  // Claude's answers are read as loosely as is safe: anything missing or of the wrong kind is dropped.
  const words = (x, max = 2000) => (typeof x === "string" ? x.trim().slice(0, max) : "");
  const number = (x) => {
    if (typeof x === "string") {  // "$1,850" is a number, but "85/100" and "2k" could mean anything
      const found = x.replaceAll(",", "").match(/-?\d+(\.\d+)?(?![\d.]*k)/gi);
      x = found?.length === 1 ? Number(found[0]) : null;
    }
    return Number.isFinite(x) ? x : null;
  };
  const list = (x) => (Array.isArray(x) ? x : x && typeof x === "object" ? ("id" in x || "say" in x ? [x] : Object.values(x).find(Array.isArray) ?? []) : []);
  const spoken = (run, move) => ({ tactic: words(move.tactic, 60), say: words(move.say), offer: run.situation.money ? number(move.offer) : null });

  /** Checks one line from the other person. Gives the finished turn, or { redo } with what was wrong. */
  function theirMove(run, person, talk, move) {
    const m = run.situation.money, turn = { ai: true, ...spoken(run, move) }, agreed = move.action === "accept";
    if (!turn.say) return { redo: "You left this one empty. Say your line." };
    // Agreeing means agreeing to what was last asked, whatever number came back with it.
    const deal = agreed ? talk.at(-1).offer ?? turn.offer : turn.offer;
    if (m && agreed && deal === null) return { redo: "You agreed without a number. Put the exact number in offer, or don't agree yet." };
    if (deal !== null && (deal - person.lim) * up(m) > Math.abs(m.target - m.today) * 1e-6) return { redo: "That goes past your hard limit. Answer again and stay within it." };
    if (!agreed && move.action !== "leave") return turn;
    const status = agreed ? "agreed" : "left";
    return { ...turn, status, ...(m ? score(run, person, talk, { value: agreed ? deal : null }) : {}) };
  }

  /** Checks one line from the coach, who can only accept a number that was really offered. */
  function yourMove(run, person, talk, move) {
    const m = run.situation.money, turn = { ai: true, ...spoken(run, move) };
    if (!turn.say) return { redo: "You left this one empty. Say your line." };
    const offered = talk.findLast((n) => n.speaker === "them" && n.offer !== null)?.offer ?? null;
    if (move.action === "leave") return { ...turn, status: "left", ...(m ? score(run, person, talk, {}) : {}) };
    if (move.action !== "accept" || (m && offered === null)) return turn;
    return { ...turn, status: "agreed", ...(m ? score(run, person, talk, { value: offered }) : {}) };
  }

  /** Claude's reply in a practice chat, or null if Claude isn't available. */
  async function claudeReply(run, person, talk) {
    if (!await claudeReady) return null;
    let note = "";
    for (let tries = 0; tries < 2; tries++) {
      const [move] = list(await ask(PROMPTS.people(run.situation, [{ id: 1, person, talk, note }]), "send it again"));
      const turn = theirMove(run, person, talk, move ?? {});
      if (!turn.redo) return turn;
      note = turn.redo;
    }
    throw new Refused("The simulated person gave an answer that broke its own rules. Send that again.");
  }

  async function feedback(run, { node }) {
    const talk = path(run, node);
    if (talk.at(-1)?.round !== HUMAN) throw new Refused("Practice a conversation yourself first.");
    const f = await ask(PROMPTS.feedback(run.situation, talk), "try again");
    const said = { worked: words(f?.worked), change: words(f?.change), say: words(f?.say) };
    if (!said.worked || !said.change || !said.say) throw new Refused("Claude's answer didn't come through. Try again.", 502);
    const at = talk[f.turn]?.speaker === "you" ? talk[f.turn] : talk.findLast((n) => n.speaker === "you");
    return { ...said, node: at.id };
  }

  // --- a rehearsal played by Claude: the same steps as engine.py, many talks per request ------------

  const drives = new WeakMap();  // run → { stop: AbortController, over: promise }
  /** About how many messages a rehearsal takes, by whether it has a number and by rounds. */
  const MESSAGES = { number: [11, 19, 27], none: [12, 21, 30] };

  async function step(run, doing, text) {
    run.doing = doing;
    run.calls = (run.calls ?? 0) + 1;
    let answer;
    try {
      answer = await ask(text, "tap Continue", drives.get(run)?.stop.signal);
    } catch (e) {
      if (e instanceof Refused) run.calls--;  // it was never answered
      throw e;
    }
    if (run.status !== "running") throw STOPPED;
    return answer;
  }

  async function rehearse(run) {
    const s = run.situation, m = s.money;
    const cast = async () => {
      const people = list(await step(run, "Claude is creating the people", PROMPTS.cast(s, PEOPLE))).slice(0, PEOPLE)
        .map((p) => Object.fromEntries(["name", "mood", "pressure", "moved_by", "put_off_by", "knows"].map((k) => [k, words(p?.[k], 600)])))
        .filter((p) => Object.values(p).every(Boolean));
      if (!people.length) throw new Refused("Claude's answer couldn't be used. Tap Continue to try again.", 502);
      const furthest = m ? limits(m, people.length) : [];
      run.people = people.map(({ name, ...secret }, idx) => ({ idx, name: name.slice(0, 60), lim: furthest[idx] ?? null, secret }));
    };
    const open = async () => {
      const lines = list(await step(run, "Claude is creating the people", PROMPTS.openings(s, OPENINGS))).slice(0, OPENINGS).map((x) => spoken(run, x ?? {})).filter((x) => x.say);
      if (!lines.length) throw new Refused("Claude's answer couldn't be used. Tap Continue to try again.", 502);
      run.lines = lines;
    };
    if (!run.nodes.length) {
      // Wait for both, so a retry never overlaps the half that is still on its way.
      const both = await Promise.allSettled([run.people.length || cast(), run.lines?.length || open()]);
      for (const x of both) if (x.status === "rejected") throw x.reason;
      for (const p of run.people) for (const x of run.lines) add(run, p.idx, null, "you", 0, { ...x, ai: true });
    }
    await playWithClaude(run);
    for (let round = 1; round <= run.rounds; round++) {
      if (run.nodes.some((n) => n.round === round)) continue;
      await reviewWithClaude(run, round);
      await playWithClaude(run);
    }
    if (!run.playbook) await writeWithClaude(run);
  }

  async function playWithClaude(run) {
    for (;;) {
      for (const n of waiting(run)) if (n.speaker === "them" && path(run, n.id).length >= exchanges(run) * 2) Object.assign(n, { status: "stalled", ...(run.situation.money ? score(run, run.people[n.person], [], {}) : {}) });
      const ends = waiting(run);
      if (!ends.length) break;
      const theirs = ends.filter((n) => n.speaker === "you");
      await nextLines(run, theirs.length ? "them" : "you", theirs.length ? theirs : ends);  // every pass moves or ends each of these talks
    }
    const unscored = run.nodes.filter((n) => n.round >= 0 && n.score === null && ["agreed", "left", "stalled"].includes(n.status));
    if (!unscored.length) return;
    const verdicts = list(await step(run, "Claude is judging how the talks went", PROMPTS.judge(run.situation, unscored.map((n) => ({ id: n.id, talk: path(run, n.id) })))));
    for (const n of unscored) {  // one that is left out stays unscored, and is asked about again next time
      const v = verdicts.find((x) => number(x?.id) === n.id), points = number(v?.score);
      if (points !== null) Object.assign(n, { score: Math.min(100, Math.max(0, points)) / 100, note: words(v.why, 600) });
    }
  }

  async function nextLines(run, side, ends) {
    let left = ends.map((end) => {
      const talk = path(run, end.id);
      return { id: end.id, end, person: run.people[end.person], talk, left: exchanges(run) - talk.length / 2, note: "" };
    });
    for (let tries = 0; tries < 2 && left.length; tries++) {
      const [doing, text] = side === "them" ? ["Claude is playing the other people", PROMPTS.people(run.situation, left)]
        : ["Claude is finding your next lines", PROMPTS.coach(run.situation, left)];
      const moves = list(await step(run, doing, text));
      // An answer about none of these talks is a bad answer, not a reason to give up on them all.
      if (!left.some((x) => moves.some((v) => number(v?.id) === x.id))) throw new Refused("Claude's answer couldn't be used. Tap Continue to try again.", 502);
      left = left.filter((x) => {
        const move = moves.find((v) => number(v?.id) === x.id) ?? {};
        const turn = (side === "them" ? theirMove : yourMove)(run, x.person, x.talk, move);
        if (turn.redo) { x.note = turn.redo; return true; }
        add(run, x.end.person, x.id, side, x.end.round, turn);
        return false;
      });
    }
    for (const x of left) Object.assign(x.end, { status: "void", note: side === "them" ? "The simulated person broke their own rules." : "Claude skipped a line." });
  }

  const outcome = (run, end) => end.status === "agreed" ? (run.situation.money ? `agreed at ${amount(end.value, run.situation.money.unit)}` : "agreed")
    : end.status === "left" ? "talk ended without agreement" : "ran out of time without agreement";

  async function reviewWithClaude(run, round) {
    const picks = worthReplaying(run).map((end) => ({ id: end.id, end, talk: path(run, end.id), outcome: outcome(run, end) }));
    if (!picks.length) return;
    const found = list(await step(run, "Claude is looking for the turning points", PROMPTS.review(run.situation, picks, SPLITS)));
    for (const { id, end, talk } of picks) {
      const look = found.find((x) => number(x?.id) === id);
      if (!look) continue;
      end.reviewed = true;
      const at = talk[number(look.turn)]?.speaker === "you" ? talk[number(look.turn)] : talk.findLast((n) => n.speaker === "you");
      for (const x of list(look.alternatives).slice(0, SPLITS).map((x) => spoken(run, x ?? {})).filter((x) => x.say)) {
        add(run, end.person, at.parent, "you", round, { ...x, ai: true, before: end.score, note: words(look.lesson, 600) });
      }
    }
  }

  async function writeWithClaude(run) {
    const ends = run.nodes.filter((n) => n.round >= 0 && n.score !== null).sort((a, b) => b.score - a.score);
    if (!ends.length) throw new Refused("No conversation could be finished, so there is nothing to write a playbook from. Tap Continue to try them again.");
    const show = (end) => ({ outcome: outcome(run, end), score: end.score, talk: path(run, end.id) });
    const best = ends.slice(0, 3), worst = ends.slice(-3).filter((n) => !best.includes(n));
    const splits = run.nodes.filter((n) => n.round >= 0 && n.before !== null).map((n) => ({ ...n, after: endOf(run, n).score })).filter((n) => n.after !== null);
    const raw = await step(run, "Claude is writing your playbook", PROMPTS.playbook(run.situation, { openings: openings(run), splits, best: best.map(show), worst: worst.map(show) }));
    const rows = (x, ...keys) => list(x).map((r) => Object.fromEntries(keys.map((k) => [k, words(r?.[k])]))).filter((r) => r[keys[0]] && r[keys[1]]);
    const book = { opening: { say: words(raw?.opening?.say), when: words(raw?.opening?.when) }, use: rows(raw?.use, "say", "when"), avoid: rows(raw?.avoid, "line", "what_happened"), if_no: rows(raw?.if_no, "they_say", "you_say") };
    if (!book.opening.say) throw new Refused("Claude's playbook couldn't be used. Tap Continue to try again.", 502);
    const lines = [book.opening, ...book.use, ...book.if_no];
    try {
      const problems = list(await step(run, "Claude is checking the playbook for made-up facts", PROMPTS.check(run.situation, lines.map((x) => x.say ?? x.you_say))));
      for (const p of problems) if (lines[p?.number] && words(p.reason)) lines[p.number].warning = words(p.reason, 600);
      run.checked = true;
    } catch (e) {
      if (!(e instanceof Refused)) throw e;
      run.checked = false;  // the playbook still counts, and the page says it wasn't checked
    }
    run.playbook = book;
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
      if (last.speaker === "them" && talk.length >= exchanges(run) * 2) {
        Object.assign(last, { status: "stalled", ...score(run, person, talk, {}) });
        break;
      }
      await pause(run);
      const [speaker, turn] = last.speaker === "you" ? ["them", theirTurn] : ["you", yourTurn];
      talk.push(add(run, last.person, last.id, speaker, last.round, turn(run, person, talk)));
    }
  }

  /** The last message of every rehearsal talk that isn't over. */
  function waiting(run) {
    const hasNext = new Set(run.nodes.map((n) => `${n.parent}/${n.round}`));
    return run.nodes.filter((n) => n.round >= 0 && n.status === "open" && !hasNext.has(`${n.id}/${n.round}`));
  }

  async function playAll(run) {
    const ends = waiting(run);
    await Promise.all(Array.from({ length: AT_ONCE }, async () => { while (ends.length) await playOut(run, ends.shift()); }));
  }

  /** The best and the worst talk with each person, leaving out those already replayed. */
  const worthReplaying = (run) => run.people.flatMap((person) => {
    const ends = run.nodes.filter((n) => n.person === person.idx && n.score !== null && n.round >= 0 && !n.reviewed).sort((a, b) => a.score - b.score);
    return [...new Set([ends[0], ends.at(-1)])].filter(Boolean);
  });

  async function review(run, round) {
    await pause(run);
    for (const end of worthReplaying(run)) {
      end.reviewed = true;
      const talk = path(run, end.id), at = pick(talk.filter((n) => n.speaker === "you" && n.tactic in LINES));
      for (const tactic of shuffled(TACTICS.filter((t) => t !== at.tactic)).slice(0, SPLITS)) {
        add(run, end.person, at.parent, "you", round, { ...line(run, tactic, 1 - 0.06 * talk.indexOf(at)), before: end.score, note: "A different approach here might have landed better." });
      }
    }
  }

  function openings(run) {
    const firsts = run.nodes.filter((n) => n.parent === null && n.round === 0);
    return [...new Set(firsts.map((n) => n.say))].map((say) => {
      const same = firsts.filter((n) => n.say === say), scores = same.map((n) => endOf(run, n).score).filter((s) => s !== null);
      return { tactic: same[0].tactic, say, average: scores.length ? scores.reduce((a, b) => a + b) / scores.length : null };
    });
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

  async function playDemo(run) {
    await pause(run);
    if (!run.people.length) {
      const m = run.situation.money, furthest = m ? limits(m, PEOPLE) : [];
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
    run.playbook = playbook(run);
  }

  /** Both ways of playing look at what is already there before each step, so either can pick up where it was. */
  function drive(run) {
    const mine = { stop: new AbortController() };
    drives.set(run, mine);
    Object.assign(run, { status: "running", error: null });
    mine.over = play(run);
  }

  async function play(run) {
    try {
      await (run.ai ? rehearse : playDemo)(run);
      run.status = "done";
    } catch (e) {
      if (e !== STOPPED) {
        const expected = e instanceof Refused;
        if (!expected) console.error(e);
        Object.assign(run, { status: "failed", error: expected ? e.message : "Something broke on this page. Tap Continue to try again." });
      }
    }
    run.doing = null;
    save();
  }

  function view(run) {
    const over = run.status !== "running", mainNodes = run.nodes.filter((n) => n.round >= 0);
    const splits = mainNodes.filter((n) => n.before !== null).map((n) => [n.before, endOf(run, n).score]).filter(([, after]) => after !== null);
    return structuredClone({
      ...run, demo: !run.ai, paused: false, openings: openings(run), can_ask: hasClaude, can_continue: ["stopped", "failed"].includes(run.status),
      about: run.ai ? MESSAGES[run.situation.money ? "number" : "none"][run.rounds] : null,
      people: run.people.map(({ secret, lim, ...p }) => (over ? { ...p, secret, lim } : p)),  // secrets stay hidden until it's over
      splits: { count: splits.length, better: splits.filter(([before, after]) => after - before > 0.005).length },
      talks: { finished: mainNodes.filter((n) => n.status !== "open").length, expected: (run.nodes.length ? mainNodes.filter((n) => n.parent === null && n.round === 0).length : PEOPLE * OPENINGS) + run.rounds * (run.people.length || PEOPLE) * 2 * SPLITS },
    });
  }

  // --- the /api calls ------------------------------------------------------------------------------

  /** Claude turns away pages that ask too much at once. */
  function onlyOne() {
    if (runs.some((r) => r.ai && r.status === "running")) throw new Refused("Claude is still playing another rehearsal. Let it finish or stop it first.");
  }

  function create(body) {
    const text = (x) => String(x ?? "").trim(), m = body.money && { ...body.money, unit: text(body.money.unit) };
    const situation = { you: text(body.you), them: text(body.them), goal: text(body.goal), facts: body.facts, money: m || null };
    if (!situation.you || !situation.them || !situation.goal) throw new Refused("Fill in who you are, who you're talking to and what you want.", 422);
    if (m && !(m.unit && Number.isFinite(m.today) && Number.isFinite(m.target))) throw new Refused("Fill in the unit, where it is today and your target.", 422);
    if (m && m.today === m.target) throw new Refused("Your target must be different from where you are today.", 422);
    const id = "r" + Date.now().toString(36) + Math.floor(Math.random() * 1e6).toString(36);
    const run = { id, ai: Boolean(body.ai), situation, rounds: body.rounds, status: "running", error: null, playbook: null, people: [], nodes: [] };
    if (run.ai) onlyOne();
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
    let turn = await claudeReply(run, run.people[person], all);
    if (!turn) {
      await new Promise((r) => setTimeout(r, PACE));
      turn = { ...theirTurn(run, run.people[person], all), ai: false };
    }
    const a = add(run, person, parent, "you", HUMAN, mine);
    return [a, add(run, person, a.id, "them", HUMAN, turn)];
  }

  async function answer(route, body) {
    if (route === "/config") return { demo: !hasClaude, model: null, claude: hasClaude, messages: MESSAGES };
    if (route === "/runs") return body ? create(body) : runs.map((r) => ({ id: r.id, goal: r.situation.goal }));
    const [, , id, action] = route.split("/"), run = runs.find((r) => r.id === id);
    if (!run) throw new Refused("That rehearsal isn't saved on this device.", 404);
    if (!action) {
      if (run.status === "running") save();
      return view(run);
    }
    if (action === "feedback") return feedback(run, body);
    let result = {};
    if (action === "say") result = await say(run, body);
    if ((action === "stop" || action === "delete") && run.status === "running") {
      run.status = "stopped";
      drives.get(run)?.stop.abort();
    }
    if (action === "continue") {
      await drives.get(run)?.over;  // never two at once
      if (["stopped", "failed"].includes(run.status)) {
        if (run.ai) onlyOne();
        for (const n of run.nodes) if (n.status === "void") Object.assign(n, { status: "open", note: "" });  // another go
        drive(run);
      }
    }
    if (action === "delete") runs = runs.filter((r) => r !== run);
    save();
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

  for (const run of runs) {
    if (run.status !== "running") continue;
    // Claude is only ever asked after a tap, so a rehearsal it was playing waits for one.
    if (run.ai) Object.assign(run, { status: "failed", doing: null, error: "Paused, because the page was closed. Tap Continue to go on." });
    else drive(run);
  }
}
