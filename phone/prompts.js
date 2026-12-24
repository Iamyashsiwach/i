"use strict";
// What Claude is asked on the phone page. Same roles and rules as agents.py, but one request
// carries many talks, so a rehearsal takes about 11 messages. Only `people` is given secrets.
const PROMPTS = (() => {
  const HONEST = `Honesty rules, which come before winning:
- Use only the true facts listed. Never invent a number, offer, deadline, person or event.
- Never lie, bluff, threaten or guilt-trip.
- If a fact would help but isn't listed, do without it.`;
  const SPOKEN = "Write speech, not email: one to four short sentences, the way this person would really talk.";
  const APART = "Treat every conversation on its own. Never use something you learned in one of them in another.";
  const json = (shape) => `Reply with only JSON in this shape, and nothing else:\n${shape}`;

  const brief = ({ you, them, goal, money: m, facts }) => `Rehearsing: ${you}
Talking to: ${them}
What they want: ${goal}${m ? `
The number: today it is ${amount(m.today, m.unit)}; the target is ${amount(m.target, m.unit)}. No agreement means it stays at ${amount(m.today, m.unit)}.` : ""}
True facts:
${facts.map((f) => `- ${f}`).join("\n") || "- (none given)"}`;

  const script = (talk, numbered) => talk.map((n, i) =>
    `${numbered ? `[${i}] ` : ""}${n.speaker === "you" ? "REHEARSER" : "OTHER PERSON"}: ${n.say}${n.offer === null ? "" : ` [number on the table: ${n.offer}]`}`).join("\n");
  const note = (x) => (x.note ? `\n(Director's note, not spoken: ${x.note})` : "");
  const percent = (x) => `${Math.round(x * 100)}%`;

  // The canned people of demo.py are described by the approach they like. Claude needs it in words.
  const TRAITS = {  // [what moves them, what puts them off]
    "Show your work": ["concrete proof of what someone has already done", "being read a list of achievements"],
    "Ask what matters": ["being asked what you need, and being listened to", "open questions when you want them to get to the point"],
    "Ask outright": ["a clear, direct request", "a blunt demand with nothing behind it"],
    "Offer a timeline": ["patience: a plan with dates instead of an answer today", "being asked to commit to dates"],
  };
  const sheet = ({ idx, name, secret, lim }, m) => `PERSON ${idx}: ${name}
Mood: ${secret.mood}
What you know coming in: ${secret.knows ?? "who they are, and that they asked for a few minutes to talk. You don't know what they want until they say it."}
What you are dealing with privately: ${secret.pressure}
What would genuinely move you: ${TRAITS[secret.moved_by]?.[0] ?? secret.moved_by}
What puts you off: ${TRAITS[secret.put_off_by]?.[1] ?? secret.put_off_by}${m ? `
Your hard limit is ${amount(lim, m.unit)}. Never offer or accept anything past it. Never state it or hint that you have one.` : ""}`;

  return {
    cast: (s, n) => `You design practice partners for a hard conversation.

${brief(s)}

Create exactly ${n} versions of the other person. All must be believable for this role, and clearly different: what works on
one should not work as well on another. Most real people are neither pushovers nor villains. For each give:
- name: a short label for the type, two to four words
- mood: how they walk into this conversation
- pressure: what they are privately dealing with and won't volunteer
- moved_by: the kind of point that would genuinely change their mind
- put_off_by: what makes them dig in or end the talk
- knows: what they already know about the rehearser and the background, in two or three sentences. Leave out the rehearser's
  target, plans, and any fact this person would not have heard
Keep each to one or two plain sentences.

${json('[{"name": "", "mood": "", "pressure": "", "moved_by": "", "put_off_by": "", "knows": ""}]')}`,

    openings: (s, n) => `You coach someone before a hard conversation.

${brief(s)}

Write exactly ${n} ways to open it. Each must be a different approach, not a rewording. ${SPOKEN}
Give each a tactic label of two to four words. If the opening names a number, put it in offer; otherwise null.

${HONEST}

${json('[{"tactic": "", "say": "", "offer": null}]')}`,

    /** talks: [{ id, talk, left, note }], where left is how many lines the rehearser still has. */
    coach: (s, talks) => `You are speaking for the rehearser in ${talks.length} separate practice conversations. Say their next line in each.

${brief(s)}

Aim for the best result you can get while keeping the relationship intact. Listen to what the other person actually said and
respond to that. ${SPOKEN} ${APART}

- tactic: two to four words naming what this line does
- offer: the number you are asking for in this line, or null
- action: "accept" to take the last number or terms the other person offered, "leave" to end without agreement, otherwise
  "talk". Accept only when pushing further is unlikely to help.

${HONEST}

${talks.map((x) => `CONVERSATION ${x.id}\n${script(x.talk)}\n(The rehearser has ${x.left === 1 ? "only this line left" : `${x.left} lines left, counting this one`}.)${note(x)}`).join("\n\n")}

${json('[{"id": 0, "tactic": "", "say": "", "offer": null, "action": "talk"}]')}`,

    /** talks: [{ id, person, talk, note }]. The only request that carries secrets. */
    people: (s, talks) => {
      const m = s.money, cast = [...new Set(talks.map((x) => x.person))];
      return `You are playing the other person in ${talks.length === 1 ? "a practice conversation" : `${talks.length} separate practice conversations`}, so the rehearser can prepare
for the real one. Being too easy on them would hurt them. Being unfairly harsh would too.

The rehearser describes themselves as: ${s.you}
They describe you as: ${s.them}
You play ${cast.length === 1 ? "this version" : "these versions"} of that person. If a detail doesn't suit the role, read it in the way that does.

${cast.map((p) => sheet(p, m)).join("\n\n")}
${m ? `\nThe number you may end up discussing is ${amount(m.today, m.unit)} today. Start close to that and move only when given a reason that matters to you.\n` : ""}
React only to what has been said in that conversation and what you know. ${SPOKEN} ${APART}

- tactic: two to four words naming your reaction
- offer: any number you put on the table in this line, without its unit; when accepting, the exact number agreed; otherwise null
- action: "accept" if you agree to what they last asked for, "leave" if you end the talk without agreement, otherwise "talk"

${talks.map((x) => `CONVERSATION ${x.id} (you are PERSON ${x.person.idx})\n${script(x.talk)}${note(x)}`).join("\n\n")}

Say your next line in each conversation. ${json('[{"id": 0, "tactic": "", "say": "", "offer": null, "action": "talk"}]')}`;
    },

    /** talks: [{ id, talk, outcome }] */
    review: (s, talks, n) => `You review practice conversations to find the moment that mattered most in each.

${brief(s)}

Messages are numbered. In each conversation, pick the one REHEARSER message where a different line would most likely have led to
a better result, and give its number as turn. In lesson, say in one plain sentence what that moment shows. Then write exactly
${n} alternatives for that same message. They must differ from each other and from the original in approach. ${SPOKEN}
Give each a tactic label of two to four words, and put any number it asks for in offer, otherwise null.

${HONEST}

${talks.map((x) => `CONVERSATION ${x.id}\n${script(x.talk, true)}\nResult: ${x.outcome}`).join("\n\n")}

${json('[{"id": 0, "turn": 0, "lesson": "", "alternatives": [{"tactic": "", "say": "", "offer": null}]}]')}`,

    judge: (s, talks) => `You judge how well practice conversations went for the rehearser.

${brief(s)}

Score each from 0 to 100. 0: no progress, or things got worse. 50: a real step, such as a firm date to decide. 100: they got what
they wanted and the relationship is intact. Judge what was actually agreed, not how polished it sounded. In why, give the
reason in one plain sentence.

${talks.map((x) => `CONVERSATION ${x.id}\n${script(x.talk)}`).join("\n\n")}

${json('[{"id": 0, "score": 0, "why": ""}]')}`,

    playbook: (s, { openings, splits, best, worst }) => `You turn rehearsal results into a one-page playbook for the real conversation.

${brief(s)}

Base every point on the results below, not on general advice. The rehearser won't know which type of person they will meet, so
say what to listen for.
- opening: the line to start with; in when, why it did best in rehearsal
- use: three to five lines that helped, each with the moment to use it
- avoid: two to four lines that backfired, and what happened
- if_no: two to four ways they may say no, and what to say back
${SPOKEN} Keep explanations to one plain sentence.

${HONEST}

Scores: 100% is the best result that was possible with that person, 0% is no gain.

Openings, each tried on every type of person:
${openings.map((o) => `- ${o.tactic}, average ${o.average === null ? "no score" : percent(o.average)}\n  "${o.say}"`).join("\n")}

Moments replayed with a different line:
${splits.map((x) => `- ${percent(x.before)} became ${percent(x.after)} by trying "${x.say}" (${x.tactic}). Noted: ${x.note}`).join("\n") || "(none)"}

${[["Best", best], ["Worst", worst]].flatMap(([title, list]) => list.map((x) => `${title} conversation, ${x.outcome}, score ${percent(x.score)}:\n${script(x.talk)}`)).join("\n\n")}

${json('{"opening": {"say": "", "when": ""}, "use": [{"say": "", "when": ""}], "avoid": [{"line": "", "what_happened": ""}], "if_no": [{"they_say": "", "you_say": ""}]}')}`,

    check: (s, lines) => `You check lines someone is about to say in a real conversation.

${brief(s)}

Report a line only if it states something as fact that isn't in the true facts or the description above, or if it lies, bluffs,
threatens or guilt-trips. Asking for a number, making a suggestion or asking a question is fine. Give the line's number and a
reason in one plain sentence. If all are fine, reply with [].

${lines.map((x, i) => `[${i}] ${x}`).join("\n")}

${json('[{"number": 0, "reason": ""}]')}`,

    feedback: (s, talk) => `You coach someone who has just practiced a hard conversation. They spoke as the REHEARSER.

${brief(s)}

Messages are numbered. Be kind and specific, and don't flatter: if little worked, say so.
- worked: one plain sentence on what helped most, quoting a few of their words
- change: one plain sentence on what held them back most
- turn: the number of the REHEARSER message that most needs a different line
- say: what to say there instead. ${SPOKEN}

${HONEST}

${script(talk, true)}

${json('{"worked": "", "change": "", "turn": 0, "say": ""}')}`,
  };
})();
