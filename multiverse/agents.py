"""The agents. Only `reply` and `judge` are ever handed a person, so nobody else can see a secret."""

from .llm import Budget, Claude
from .models import Cast, Check, Feedback, Line, Move, Openings, Playbook, Review, Secret, Situation, Verdict

HONEST = """Honesty rules, which come before winning:
- Use only the true facts listed. Never invent a number, offer, deadline, person or event.
- Never lie, bluff, threaten or guilt-trip.
- If a fact would help but isn't listed, do without it."""

SPOKEN = "Write speech, not email: one to four short sentences, the way this person would really talk."


def num(x: float) -> str:
    return f"{x:,.10g}"


def brief(s: Situation) -> str:
    facts = "\n".join(f"- {f}" for f in s.facts) or "- (none given)"
    money = ""
    if s.money:
        today, target = s.money.show(s.money.today), s.money.show(s.money.target)
        money = f"\nThe number: today it is {today}; the target is {target}. No agreement means it stays at {today}."
    return f"Rehearsing: {s.you}\nTalking to: {s.them}\nWhat they want: {s.goal}{money}\nTrue facts:\n{facts}"


def script(talk: list[dict], numbered: bool = False) -> list[str]:
    who = {"you": "REHEARSER", "them": "OTHER PERSON"}
    out = []
    for i, n in enumerate(talk):
        offer = f" [number on the table: {num(n['offer'])}]" if n["offer"] is not None else ""
        out.append(f"{f'[{i}] ' if numbered else ''}{who[n['speaker']]}: {n['say']}{offer}")
    return out or ["(Nobody has spoken yet.)"]


def evidence(results: dict) -> list[str]:
    def pct(x):
        return "no score" if x is None else f"{x:.0%}"

    openings = [f'- {o["tactic"]}, average {pct(o["average"])}, results: {"; ".join(o["ends"])}\n  "{o["say"]}"'
                for o in results["openings"]]
    splits = [f'- {pct(x["before"])} became {pct(x["after"])} by trying "{x["say"]}" ({x["tactic"]}). '
              f'Noted: {x["lesson"]}' for x in results["splits"]]
    talks = [f"{title} conversation, {t['outcome']}, score {pct(t['score'])}:\n" + "\n".join(script(t["talk"]))
             for title in ("best", "worst") for t in results[title]]
    return ["Scores: 100% is the best result that was possible with that person, 0% is no gain.",
            "Openings, each tried on every type of person:\n" + "\n".join(openings),
            "Moments replayed with a different line:\n" + ("\n".join(splits) or "(none)"), *talks]


class ClaudeAgents:
    """`ai` does what is done once and read closely: the people, openings, reviews, playbook and feedback. `talks` plays
    and scores the many simulated talks. That is about nine calls in ten, so a cheap model there is most of the saving."""

    demo = False

    def __init__(self, ai: Claude, talks: Claude | None = None):
        self.ai, self.talks, self.keep = ai, talks or ai, ai.keep

    def for_practice(self) -> "ClaudeAgents":
        """The better model for everything: a talk with the person themselves is only a few calls."""
        return ClaudeAgents(self.ai)

    async def cast(self, budget: Budget, s: Situation, n: int) -> list[Secret]:
        system = f"""You design practice partners for a hard conversation.

{brief(s)}

Create exactly {n} versions of the other person. All must be believable for this role, and clearly
different: what works on one should not work as well on another. Most real people are neither pushovers
nor villains. For each give:
- name: a short label for the type, such as "Squeezed by budget"
- mood: how they walk into this conversation
- pressure: what they are privately dealing with and won't volunteer
- moved_by: the kind of point that would genuinely change their mind
- put_off_by: what makes them dig in or end the talk
- knows: what they already know about the rehearser and the background, in two or three sentences. Leave out
  the rehearser's target, plans, and any fact this person would not have heard"""
        cast = await self.ai.ask(budget, Cast, system, [f"Create the {n} people."], effort="medium")
        return cast.people[:n]

    async def openings(self, budget: Budget, s: Situation, n: int) -> list[Line]:
        system = f"""You coach someone before a hard conversation.

{brief(s)}

Write exactly {n} ways to open it. Each must be a different approach, not a rewording.
{SPOKEN}
Give each a tactic label of two to four words. If the opening names a number, put it in offer; otherwise null.

{HONEST}"""
        return (await self.ai.ask(budget, Openings, system, ["Write the openings."], effort="medium")).lines[:n]

    async def coach(self, budget: Budget, s: Situation, talk: list[dict], playbook: str | None) -> Move:
        extra = f"\n\nYou rehearsed this earlier. Notes from that rehearsal:\n{playbook}" if playbook else ""
        system = f"""You are speaking for the rehearser in a practice conversation. Say their next line.

{brief(s)}

Aim for the best result you can get while keeping the relationship intact. Listen to what the other person
actually said and respond to that. {SPOKEN}

- tactic: two to four words naming what this line does
- offer: the number you are asking for in this line, or null
- action: "accept" to take the last number or terms the other person offered, "leave" to end without
  agreement, otherwise "talk". Accept only when pushing further is unlikely to help.

{HONEST}{extra}"""
        return await self.talks.ask(budget, Move, system, script(talk))

    async def reply(self, budget: Budget, s: Situation, person: dict, talk: list[dict], note: str) -> Move:
        secret = person["secret"]
        limit = ""
        if s.money:
            limit = f"""
Your hard limit is {s.money.show(person['lim'])}. Never offer or accept anything past it. Never state it
or hint that you have one. Start close to {s.money.show(s.money.today)} and move only when given a reason that matters to you."""
        system = f"""You are playing the other person in a practice conversation, so the rehearser can prepare
for the real one. Being too easy on them would hurt them. Being unfairly harsh would too.

The rehearser is: {s.you}
You are: {s.them}
What you know coming in: {secret['knows']}
Your type: {secret['name']}
Your mood: {secret['mood']}
What you are dealing with privately: {secret['pressure']}
What would genuinely move you: {secret['moved_by']}
What puts you off: {secret['put_off_by']}{limit}

React only to what has been said and what you know. {SPOKEN}

- tactic: two to four words naming your reaction
- offer: any number you put on the table in this line; when accepting, the exact number agreed; otherwise null
- action: "accept" if you agree to what they last asked for, "leave" if you end the talk without agreement,
  otherwise "talk" """
        lines = script(talk) + ([f"(Director's note, not spoken: {note})"] if note else [])
        return await self.talks.ask(budget, Move, system, lines)

    async def review(self, budget: Budget, s: Situation, talk: list[dict], outcome: str, n: int) -> Review:
        system = f"""You review a practice conversation to find the moment that mattered most.

{brief(s)}

Messages are numbered. Pick the one REHEARSER message where a different line would most likely have led to a
better result, and give its number as turn. In lesson, say in one plain sentence what that moment shows.
Then write exactly {n} alternatives for that same message. They must differ from each other and from the
original in approach. {SPOKEN} Give each a tactic label of two to four words, and put any number it asks
for in offer, otherwise null.

{HONEST}"""
        lines = [*script(talk, numbered=True), f"Result: {outcome}"]
        return await self.ai.ask(budget, Review, system, lines, effort="medium")

    async def feedback(self, budget: Budget, s: Situation, talk: list[dict]) -> Feedback:
        system = f"""You coach someone who has just practiced a hard conversation. They spoke as the REHEARSER.

{brief(s)}

Messages are numbered. Be kind and specific, and don't flatter: if little worked, say so.
- worked: one plain sentence on what helped most, quoting a few of their words
- change: one plain sentence on what held them back most
- turn: the number of the REHEARSER message that most needs a different line
- say: what to say there instead. {SPOKEN}

{HONEST}"""
        return await self.ai.ask(budget, Feedback, system, script(talk, numbered=True), effort="medium")

    async def judge(self, budget: Budget, s: Situation, person: dict, talk: list[dict]) -> Verdict:
        system = f"""You judge how well a practice conversation went for the rehearser.

{brief(s)}

Privately, the other person was dealing with: {person['secret']['pressure']}

Score 0 to 100. 0: no progress, or things got worse. 50: a real step, such as a firm date to decide.
100: they got what they wanted and the relationship is intact. Judge what was actually agreed, not how
polished it sounded. In why, give the reason in one plain sentence."""
        return await self.talks.ask(budget, Verdict, system, script(talk), effort="medium")

    async def playbook(self, budget: Budget, s: Situation, results: dict, problems: list[str]) -> Playbook:
        fix = "\n\nA checker found problems in your last version. Fix them:\n" + "\n".join(problems) if problems else ""
        system = f"""You turn rehearsal results into a one-page playbook for the real conversation.

{brief(s)}

Base every point on the results you are given, not on general advice. The rehearser won't know which type of
person they will meet, so say what to listen for. Leave warning as null everywhere.
- opening: the line to start with; in when, why it did best in rehearsal
- use: three to five lines that helped, each with the moment to use it
- avoid: two to four lines that backfired, and what happened
- if_no: two to four ways they may say no, and what to say back
{SPOKEN} Keep explanations to one plain sentence.

{HONEST}{fix}"""
        return await self.ai.ask(budget, Playbook, system, evidence(results), max_tokens=8_000,
                                 effort="medium", last_step=True)

    async def check(self, budget: Budget, s: Situation, lines: list[str]) -> Check:
        system = f"""You check lines someone is about to say in a real conversation.

{brief(s)}

Report a line only if it states something as fact that isn't in the true facts or the description above, or if
it lies, bluffs, threatens or guilt-trips. Asking for a number, making a suggestion or asking a question is
fine. Give the line's number and a reason in one plain sentence. If all are fine, return an empty list."""
        numbered = [f"[{i}] {x}" for i, x in enumerate(lines)]
        return await self.ai.ask(budget, Check, system, numbered, effort="medium", last_step=True)
