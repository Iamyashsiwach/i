"""Stand-in agents with canned lines and simple rules. No AI, no key, no cost.

They let you try the page and test the engine. What they say teaches you nothing about people.
"""

import asyncio
import math
import random
import re

from .models import Avoid, Cast, Check, Comeback, Line, Move, Playbook, Review, Secret, Situation, Tip, Verdict

LINES = {
    "Show your work": "Here's what I'd point to: {fact}. I'd like us to talk about {ask}.",
    "Ask what matters": "Before I get into it, what would you need to see to feel good about {ask}?",
    "Ask outright": "I'll be direct. I'm asking for {ask}.",
    "Offer a timeline": "If now is hard, could we agree on {ask} and a date it takes effect?",
}
CAST = [
    ("By the book", "Show your work", "Ask outright", "Has to justify every decision to someone above."),
    ("Squeezed by budget", "Offer a timeline", "Ask outright", "Was told last week to hold costs down."),
    ("Wants to help", "Ask what matters", "Show your work", "Worries about being unfair to others."),
    ("Always in a hurry", "Ask outright", "Ask what matters", "Has three bigger problems today."),
]


class DemoAgents:
    demo = True
    keep = 0.0

    def __init__(self, pace: float = 0):
        self.pace = pace

    def for_practice(self):
        return self

    async def _pause(self):
        await asyncio.sleep(self.pace * random.uniform(0.5, 1.5))

    @staticmethod
    def _line(s: Situation, tactic: str, share: float = 1.0) -> Line:
        fact = s.facts[0].rstrip(".") if s.facts else "how things have gone so far"
        offer, ask = None, "this"
        if s.money:
            offer = _step(s, s.money.target, share)
            ask = s.money.show(offer)
        return Line(tactic=tactic, say=LINES[tactic].format(fact=fact, ask=ask), offer=offer)

    async def cast(self, budget, s, n) -> list[Secret]:
        await self._pause()
        return Cast(people=[
            Secret(name=name, mood="Polite, a little guarded.", pressure=pressure, moved_by=likes,
                   put_off_by=dislikes, knows="You asked for a few minutes to talk.")
            for name, likes, dislikes, pressure in (CAST[i % len(CAST)] for i in range(n))
        ]).people

    async def openings(self, budget, s, n) -> list[Line]:
        await self._pause()
        return [self._line(s, t) for t in list(LINES)[:n]]

    async def coach(self, budget, s, talk, playbook) -> Move:
        await self._pause()
        turn = sum(n["speaker"] == "you" for n in talk)
        offer = next((n["offer"] for n in reversed(talk) if n["speaker"] == "them" and n["offer"] is not None), None)
        rng = random.Random("".join(n["say"] for n in talk) + str(playbook))
        line = self._line(s, rng.choice(list(LINES)), max(0.4, 1 - 0.12 * turn))
        # Nobody asks for less than they have just been offered.
        if offer is not None and (turn >= 4 or (offer - line.offer) * (s.money.target - s.money.today) >= 0):
            return Move(tactic="Take the deal", say=f"{s.money.show(offer)} works for me. Thank you.",
                        offer=offer, action="accept")
        return Move(**line.model_dump(), action="talk")

    async def reply(self, budget, s, person, talk, note) -> Move:
        await self._pause()
        secret, yours = person["secret"], [n for n in talk if n["speaker"] == "you"]
        warmth = sum({secret["moved_by"]: 0.4, secret["put_off_by"]: 0.02}.get(n["tactic"], 0.16) for n in yours)
        if sum(n["tactic"] == secret["put_off_by"] for n in yours) >= 2:
            return Move(tactic="Shuts it down", say="We're going in circles. Let's leave it there.",
                        offer=None, action="leave")
        if not s.money:
            if warmth >= 0.75:
                return Move(tactic="Comes around", say="All right. I can see you've thought about this. Yes.",
                            offer=None, action="accept")
            return Move(tactic="Not yet", say="I hear you, but I'm not there yet.", offer=None, action="talk")
        can_do = _step(s, person["lim"], min(1, warmth))
        asked = yours[-1]["offer"]
        up = 1 if s.money.target > s.money.today else -1
        if asked is None:
            typed = _numbers(yours[-1]["say"], s.money.unit)
            # A number on the wrong side of today, such as a year, isn't what they are asking for.
            asked = next((x for x in reversed(typed) if (x - s.money.today) * up > 0), None)
        if asked is not None and (can_do - asked) * up >= 0:
            return Move(tactic="Agrees", say=f"{s.money.show(asked)}? Yes, I can do that.",
                        offer=asked, action="accept")
        return Move(tactic="Counters", say=f"That's more than I can do. I could look at {s.money.show(can_do)}.",
                    offer=can_do, action="talk")

    async def review(self, budget, s, talk, outcome, n) -> Review:
        await self._pause()
        turns = [i for i, x in enumerate(talk) if x["speaker"] == "you" and x["tactic"] in LINES]
        rng = random.Random(outcome + talk[-1]["say"] + str(len(talk)))
        turn = rng.choice(turns)
        others = [t for t in LINES if t != talk[turn]["tactic"]]
        rng.shuffle(others)
        return Review(turn=turn, lesson="A different approach here might have landed better.",
                      alternatives=[self._line(s, t, 1 - 0.06 * turn) for t in others[:n]])

    async def judge(self, budget, s, person, talk) -> Verdict:
        liked = sum(n["tactic"] == person["secret"]["moved_by"] for n in talk)
        base = {"accept": 70}.get(talk[-1].get("action"), 15)
        return Verdict(score=min(100, base + 10 * liked), why="Demo score from a simple rule.")

    async def playbook(self, budget, s, results, problems) -> Playbook:
        await self._pause()
        ranked = sorted(results["openings"], key=lambda o: o["average"] or 0, reverse=True)
        best, worst = ranked[0], ranked[-1]
        spare = [self._line(s, t).say for t in LINES if t not in (best["tactic"], worst["tactic"])]
        return Playbook(
            opening=Tip(say=best["say"], when="It had the best average across all three people."),
            use=[Tip(say=x, when="When they hesitate but keep talking.") for x in spare],
            avoid=[Avoid(line=worst["say"], what_happened="It had the lowest average of the openings.")],
            if_no=[Comeback(they_say="That's more than I can do.", you_say="What could you do today, and what would need to change for the rest?")],
        )

    async def check(self, budget, s, lines) -> Check:
        await self._pause()
        return Check(problems=[])


def _numbers(text: str, unit: str) -> list[float]:
    """The numbers in a line. If any come with the unit, only those: "2%, after 5 years here" asks for 2."""
    u = re.escape(unit)
    spoken = {"%": "|per ?cent", "$": "|dollars?", "€": "|euros?", "£": "|pounds?", "₹": "|rupees?"}.get(unit, "")
    found = re.findall(rf"({u}\s*)?(\d+(?:\.\d+)?)(\s*(?:{u}{spoken}))?", text.replace(",", ""), re.IGNORECASE)
    sure = [x for x in found if x[0] or x[2]]
    return [float(x[1]) for x in sure or found]


def _step(s: Situation, end: float, share: float) -> float:
    """A round number part of the way from today to `end`, never past it."""
    span = end - s.money.today
    step = 10 ** (math.floor(math.log10(abs(s.money.target - s.money.today))) - 1)
    return round(s.money.today + math.copysign(math.floor(abs(span) * share / step + 1e-9) * step, span), 10)
