"""Runs a rehearsal: cast the people, play every talk, split the ones worth splitting, write it up.

LangGraph drives the steps and remembers how far it got. The tree in SQLite is the source of truth,
and each step first looks at what is already there, so doing a step twice after a crash is harmless.
"""

import asyncio
import json
import logging
from functools import partial
from typing import TypedDict

import anthropic
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .llm import AgentError, Budget, BudgetExceeded
from .models import NewRun, Playbook, Situation
from .scoring import deal_score, hidden_limits, within_limit
from .store import EXAM, EXAM_WITH_PLAYBOOK, HUMAN, Store

PEOPLE, OPENINGS, ALTERNATIVES, EXCHANGES = 3, 4, 2, 6
AT_ONCE = 6  # talks played at the same time

log = logging.getLogger(__name__)
# One talk can fail on these. Anything else (bad key, no credit) would fail them all, so the run stops.
PASSING = (AgentError, anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError)


class Refused(Exception):
    """The request can't be done, with a reason fit to show the person."""


class RunFailed(Exception):
    pass


class State(TypedDict, total=False):
    run: str
    round: int
    draft: dict
    problems: list[str]
    tries: int
    gave_up: bool


class Engine:
    def __init__(self, store: Store, saver, demo, live=None):
        self.store, self.demo, self.live = store, demo, live
        self.tasks: dict[str, asyncio.Task] = {}
        self.budgets: dict[str, Budget] = {}
        self.saver, self.graph = saver, self._graph().compile(checkpointer=saver)

    def _graph(self) -> StateGraph:
        g = StateGraph(State)
        for name in ("cast", "open", "play", "review", "write", "check"):
            g.add_node(name, getattr(self, f"_{name}"))
        g.add_edge(START, "cast")
        g.add_edge("cast", "open")
        g.add_conditional_edges("open", self._after_open, ["play", "review"])
        g.add_edge("play", "review")
        g.add_conditional_edges("review", self._after_review, ["play", "write"])
        g.add_conditional_edges("write", lambda s: END if s.get("gave_up") else "check", ["check", END])
        g.add_conditional_edges("check", lambda s: "write" if s["problems"] else END, ["write", END])
        return g

    # --- starting and stopping -----------------------------------------------------------------

    def start(self, new: NewRun) -> str:
        run = self.store.new_run(new, demo=self.live is None)
        self._launch(run)
        return run

    def resume_all(self):
        for run in self.store.running():
            if self.live or self.store.run(run)["demo"]:
                self._launch(run)  # an AI run without a key stays paused until there is one

    def _launch(self, run: str, afresh: bool = False):
        self.tasks[run] = task = asyncio.create_task(self._drive(run, afresh))
        task.add_done_callback(lambda _: self.tasks.pop(run, None))

    def resume(self, run: str):
        """Go on with a rehearsal that was stopped or ran into a problem."""
        if run in self.tasks:
            return
        row, agents, budget, _ = self._context(run)
        if row["status"] not in ("stopped", "failed"):
            raise Refused("This rehearsal has already finished.")
        budget.keep = agents.keep
        self.store.reopen(run)
        self.store.set_status(run, "running")
        # The steps start over but skip what the tree already holds. Going on from the saved step
        # could be past the point where talks are played, and then the reopened ones never would be.
        self._launch(run, afresh=True)

    async def delete(self, run: str):
        await self.stop(run)
        self.budgets.pop(run, None)
        self.store.delete_run(run)
        await self.saver.adelete_thread(run)

    async def wait(self, run: str):
        if task := self.tasks.get(run):
            await task

    async def stop(self, run: str):
        if task := self.tasks.get(run):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.store.run(run)["status"] == "running":
                self.store.set_status(run, "stopped")

    async def close(self):
        """Shut down but leave runs marked as running, so `resume_all` picks them up."""
        tasks = list(self.tasks.values())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _drive(self, run: str, afresh: bool):
        config = {"configurable": {"thread_id": run}, "max_concurrency": AT_ONCE, "recursion_limit": 50}
        try:
            if afresh:
                await self.saver.adelete_thread(run)
            # Don't use `state.next` to tell if a run is over: it is also empty between two steps.
            # Passing None continues from the last saved step, and does nothing if that was the end.
            saved = (await self.graph.aget_state(config)).values
            await self.graph.ainvoke(None if saved else {"run": run, "round": 0}, config)
            self.store.set_status(run, "done")
        except (RunFailed, Refused, AgentError) as e:
            self.store.set_status(run, "failed", str(e))
        except BudgetExceeded:
            self.store.set_status(run, "failed", "The spending limit was reached before a playbook could be written.")
        except anthropic.AuthenticationError:
            self.store.set_status(run, "failed", "The API key was rejected. Check ANTHROPIC_API_KEY and restart.")
        except anthropic.APIError as e:
            self.store.set_status(run, "failed", f"The AI service returned an error: {e.message}")
        except Exception:
            log.exception("Run %s crashed", run)
            self.store.set_status(run, "failed", "Something broke in the app. The server log has the details.")
        finally:
            if run in self.budgets:
                self.budgets[run].keep = 0

    def _context(self, run: str):
        row = self.store.run(run)
        agents = self.demo if row["demo"] else self.live
        if agents is None:
            raise Refused("This rehearsal used AI. Set ANTHROPIC_API_KEY and restart to go on with it.")
        if run not in self.budgets:
            keep = agents.keep if row["status"] == "running" else 0
            self.budgets[run] = Budget(row["budget"], row["spent"], keep, partial(self.store.spend, run))
        return row, agents, self.budgets[run], Situation(**row["situation"])

    def raise_budget(self, run: str, dollars: float):
        self.store.raise_budget(run, dollars)
        if run in self.budgets:
            self.budgets[run].limit += dollars

    # --- graph steps ---------------------------------------------------------------------------

    async def _cast(self, state: State):
        run = state["run"]
        if not self.store.people(run):
            await self._add_people(run, PEOPLE, 0)

    async def _add_people(self, run: str, n: int, start: int) -> list[dict]:
        _, agents, budget, s = self._context(run)
        secrets = await agents.cast(budget, s, n)
        if not secrets:
            raise AgentError("The AI didn't create anyone to talk to. Try describing them in more detail.")
        limits = hidden_limits(s.money, len(secrets), f"{run}/{start}") if s.money else [None] * len(secrets)
        self.store.add_people(run, secrets, limits, start)
        return self.store.people(run)[start:]

    async def _open(self, state: State):
        run = state["run"]
        if self.store.nodes(run):
            return
        _, agents, budget, s = self._context(run)
        lines = await agents.openings(budget, s, OPENINGS)
        if not lines:
            raise AgentError("The AI didn't suggest any openings. Try describing what you want in more detail.")
        with self.store.transaction():
            for person in self.store.people(run):
                for x in lines:
                    self.store.add(run, person["idx"], None, "you", x.say, tactic=x.tactic, offer=x.offer if s.money else None)

    # These are async only so LangGraph runs them on the event loop, where the SQLite connection lives.
    async def _after_open(self, state: State):
        return self._unplayed(state["run"]) or "review"

    async def _after_review(self, state: State):
        return self._unplayed(state["run"]) or "write"

    def _unplayed(self, run: str) -> list[Send]:
        return [Send("play", {"run": run, "leaf": x}) for x in self.store.unfinished(run)]

    async def _play(self, job: dict):
        run = job["run"]
        # After a restart this talk may be further on than when it was handed out.
        leaf = self._end_of(self.store.node(job["leaf"]), self._children(run))
        person = self.store.people(run)[leaf["person"]]
        await self._play_out(run, person, self.store.path(leaf["id"]), leaf["round"])

    async def _review(self, state: State):
        run = state["run"]
        row, agents, budget, s = self._context(run)
        nodes = self.store.nodes(run)
        # After a restart the tree can be further on than the saved step.
        round = max([state["round"], *(n["round"] for n in nodes)])
        if self.store.unfinished(run):
            return {"round": round}
        round += 1
        if round > row["rounds"]:
            return {"round": round}

        picks = []
        for person in self.store.people(run):
            ends = sorted((n for n in nodes if n["person"] == person["idx"] and n["score"] is not None
                           and n["round"] >= 0 and not n["reviewed"]), key=lambda n: n["score"])
            picks += {n["id"]: n for n in (ends[:1] + ends[-1:])}.values()

        async def look(end):
            talk = self.store.path(end["id"])
            try:
                return end, talk, await agents.review(budget, s, talk, outcome(end, s), ALTERNATIVES)
            except (BudgetExceeded, *PASSING) as e:
                log.warning("Skipped a review: %s", e)

        found = [x for x in await asyncio.gather(*map(look, picks)) if x]
        with self.store.transaction():
            for end, talk, review in found:
                self.store.update(end["id"], reviewed=1)
                mine = [n for n in talk if n["speaker"] == "you"]
                chosen = talk[review.turn] if 0 <= review.turn < len(talk) else mine[-1]
                if chosen["speaker"] != "you":
                    chosen = mine[-1]
                for x in review.alternatives[:ALTERNATIVES]:
                    self.store.add(run, end["person"], chosen["parent"], "you", x.say, tactic=x.tactic,
                                   offer=x.offer if s.money else None, round=round, before=end["score"], note=review.lesson)
        return {"round": round}

    async def _write(self, state: State):
        run, tries = state["run"], state.get("tries", 0)
        _, agents, budget, s = self._context(run)
        results = self.results(run)
        if not results["best"]:
            notes = [n["note"] for n in self.store.nodes(run) if n["status"] in ("error", "void", "stopped")]
            raise RunFailed(f"No conversation could be finished. {notes[-1] if notes else ''}".strip())
        try:
            draft = await agents.playbook(budget, s, results, state.get("problems") or [])
        except (BudgetExceeded, *PASSING):
            if not tries:
                raise
            return {"gave_up": True}  # keep the first version, already saved with its warnings
        for line in draft.lines():
            line.warning = None
        return {"draft": draft.model_dump(), "tries": tries + 1}

    async def _check(self, state: State):
        run, draft = state["run"], Playbook(**state["draft"])
        _, agents, budget, s = self._context(run)
        lines = draft.lines()
        texts = [getattr(x, "say", None) or x.you_say for x in lines]
        try:
            check = await agents.check(budget, s, texts)
        except (BudgetExceeded, *PASSING):
            self.store.save_playbook(run, draft, checked=False)
            return {"problems": []}
        problems = [p for p in check.problems if 0 <= p.number < len(lines)]
        for p in problems:
            lines[p.number].warning = p.reason
        self.store.save_playbook(run, draft, checked=True)
        again = problems if state["tries"] < 2 else []
        return {"problems": [f'- "{texts[p.number]}": {p.reason}' for p in again]}

    # --- playing one talk ----------------------------------------------------------------------

    async def _play_out(self, run: str, person: dict, talk: list[dict], round: int, playbook: str | None = None) -> dict | None:
        """Take turns until the talk ends. Returns its last message."""
        _, agents, budget, s = self._context(run)
        try:
            while not talk or talk[-1]["status"] == "open":
                if talk and talk[-1]["speaker"] == "you":
                    speaker, turn = "them", await self._their_turn(agents, budget, s, person, talk)
                elif len(talk) >= EXCHANGES * 2:
                    self.store.update(talk[-1]["id"], status="stalled", **await self._score(agents, budget, s, person, talk, None))
                    talk[-1] = self.store.node(talk[-1]["id"])
                    break
                else:
                    speaker, turn = "you", await self._your_turn(agents, budget, s, person, talk, playbook)
                parent = talk[-1]["id"] if talk else None
                talk.append(self.store.node(self.store.add(run, person["idx"], parent, speaker, round=round, **turn)))
        except (BudgetExceeded, *PASSING) as e:
            if not talk:
                raise
            status = "stopped" if isinstance(e, BudgetExceeded) else "error"
            self.store.update(talk[-1]["id"], status=status, note=str(e))
        return talk[-1]

    async def _your_turn(self, agents, budget, s, person, talk, playbook) -> dict:
        m = await agents.coach(budget, s, talk, playbook)
        turn = {"tactic": m.tactic, "say": m.say, "offer": m.offer if s.money else None}
        value = None
        if m.action == "accept" and s.money:
            value = next((n["offer"] for n in reversed(talk) if n["speaker"] == "them" and n["offer"] is not None), None)
            if value is None:  # nothing on the table to accept, so it's just talk
                return turn
        if m.action == "talk":
            return turn
        status = "agreed" if m.action == "accept" else "left"
        return {**turn, "status": status, **await self._score(agents, budget, s, person, [*talk, {**turn, "speaker": "you", "action": m.action}], value)}

    async def _their_turn(self, agents, budget, s, person, talk) -> dict:
        asked, note = talk[-1]["offer"], ""
        for _ in range(2):
            m = await agents.reply(budget, s, person, talk, note)
            turn = {"tactic": m.tactic, "say": m.say, "offer": m.offer if s.money else None}
            deal = turn["offer"]
            if s.money and m.action == "accept" and asked is not None:
                deal = asked
            if s.money and m.action == "accept" and deal is None:
                note = "You agreed without a number. Put the exact number in offer, or don't agree yet."
            elif deal is not None and not within_limit(s.money, person["lim"], deal):
                note = "That goes past your hard limit. Answer again and stay within it."
            else:
                break
        else:
            return {**turn, "status": "void", "note": "The simulated person broke their own rules."}
        if m.action == "talk":
            return turn
        status, value = ("agreed", deal) if m.action == "accept" else ("left", None)
        return {**turn, "status": status, **await self._score(agents, budget, s, person, [*talk, {**turn, "speaker": "them", "action": m.action}], value)}

    async def _score(self, agents, budget, s, person, talk, value) -> dict:
        if s.money:
            return {"value": value, "score": 0.0 if value is None else deal_score(s.money, person["lim"], value)}
        verdict = await agents.judge(budget, s, person, talk)
        return {"score": min(100, max(0, verdict.score)) / 100, "note": verdict.why}

    # --- stepping in and the scorecard ---------------------------------------------------------

    def _talk_at(self, run: str, person: int, parent: int | None) -> list[dict]:
        """The talk up to the message being answered, or nothing for an opening line."""
        if not 0 <= person < len(self.store.people(run)):
            raise Refused("That person isn't part of this rehearsal.")
        talk = self.store.path(parent) if parent is not None else []
        if parent is not None:
            if not talk or talk[-1]["run"] != run or talk[-1]["person"] != person:
                raise Refused("That message isn't part of this conversation.")
            if talk[-1]["status"] != "open":
                raise Refused("That conversation is over. Pick an earlier message to try something else.")
            if talk[-1]["speaker"] != "them":
                raise Refused("You can only answer something the other person said.")
        return talk

    async def hint(self, run: str, person: int, parent: int | None) -> dict:
        """A line to try next, for someone who is stuck. It goes on what the coach would know, never on secrets."""
        talk = self._talk_at(run, person, parent)
        _, agents, budget, s = self._context(run)
        agents = agents.for_practice()
        if talk:
            return {"say": (await agents.coach(budget, s, talk, None)).say}
        if openings := self.results(run)["openings"]:
            return {"say": max(openings, key=lambda o: o["average"] or 0)["say"]}
        return {"say": (await agents.openings(budget, s, 1))[0].say}

    async def say(self, run: str, person: int, parent: int | None, text: str) -> tuple[dict, dict]:
        text = text.strip()
        if not text:
            raise Refused("Type something to say first.")
        talk = self._talk_at(run, person, parent)
        _, agents, budget, s = self._context(run)
        mine = {"tactic": "You", "say": text, "offer": None}
        turn = await self._their_turn(agents.for_practice(), budget, s, self.store.people(run)[person], [*talk, {**mine, "speaker": "you"}])
        if turn.get("status") == "void":
            raise Refused("The simulated person gave an answer that broke its own rules. Send that again.")
        if not self.store.run(run):
            raise Refused("This rehearsal was deleted.")
        with self.store.transaction():
            a = self.store.add(run, person, parent, "you", round=HUMAN, **mine)
            b = self.store.add(run, person, a, "them", round=HUMAN, **turn)
        return self.store.node(a), self.store.node(b)

    async def feedback(self, run: str, node: int) -> dict:
        """What worked in a talk the person had themselves, and a better line for its weakest moment."""
        talk = self.store.path(node)
        if not talk or talk[-1]["run"] != run or talk[-1]["round"] != HUMAN:
            raise Refused("Practice a conversation yourself first.")
        row, agents, budget, s = self._context(run)
        if row["demo"]:
            raise Refused("Feedback needs real AI, and this rehearsal is a demo.")
        f = await agents.feedback(budget, s, talk)
        mine = [n for n in talk if n["speaker"] == "you"]
        redo = talk[f.turn] if 0 <= f.turn < len(talk) and talk[f.turn]["speaker"] == "you" else mine[-1]
        said = {"worked": f.worked, "change": f.change, "say": f.say, "node": redo["id"]}
        self.store.update(node, feedback=json.dumps(said))  # it cost something, so keep it
        return said

    async def exam(self, run: str, n: int) -> list[tuple[float, float]]:
        """Score the coach without and with the playbook, on people it never rehearsed with."""
        row = self.store.run(run)
        people = await self._add_people(run, n, len(self.store.people(run)))
        notes = Playbook(**row["playbook"]).model_dump_json(exclude_none=True, indent=1)

        async def score(person, round, playbook=None):
            try:
                return (await self._play_out(run, person, [], round, playbook))["score"]
            except (BudgetExceeded, *PASSING):
                return None

        async def pair(person):
            return await asyncio.gather(score(person, EXAM), score(person, EXAM_WITH_PLAYBOOK, notes))

        # A pair only counts if both talks could be scored.
        return [(a, b) for a, b in await asyncio.gather(*map(pair, people)) if a is not None and b is not None]

    # --- reading results -----------------------------------------------------------------------

    def _children(self, run: str) -> dict[int, list[dict]]:
        kids: dict[int, list[dict]] = {}
        for n in self.store.nodes(run):
            if n["parent"] is not None:
                kids.setdefault(n["parent"], []).append(n)
        return kids

    @staticmethod
    def _end_of(node: dict, kids: dict[int, list[dict]]) -> dict:
        """Follow a talk from any message to where that same talk stopped, ignoring later splits."""
        while following := next((k for k in kids.get(node["id"], []) if k["round"] == node["round"]), None):
            node = following
        return node

    def results(self, run: str) -> dict:
        nodes, kids = [n for n in self.store.nodes(run) if n["round"] >= 0], self._children(run)
        s = Situation(**self.store.run(run)["situation"])
        openings: dict[str, dict] = {}
        for n in nodes:
            if n["parent"] is None and n["round"] == 0:
                o = openings.setdefault(n["say"], {"tactic": n["tactic"], "say": n["say"], "scores": [], "ends": []})
                end = self._end_of(n, kids)
                o["ends"].append(outcome(end, s))
                if end["score"] is not None:
                    o["scores"].append(end["score"])
        for o in openings.values():
            o["average"] = sum(o["scores"]) / len(o["scores"]) if o["scores"] else None

        splits = []
        for n in nodes:
            if n["before"] is not None and (after := self._end_of(n, kids)["score"]) is not None:
                splits.append({"tactic": n["tactic"], "say": n["say"], "lesson": n["note"], "before": n["before"], "after": after})

        ends = sorted((n for n in nodes if n["score"] is not None), key=lambda n: n["score"], reverse=True)
        best = ends[:3]
        worst = [n for n in ends[-3:] if n not in best]

        def show(end):
            return {"outcome": outcome(end, s), "score": end["score"], "talk": self.store.path(end["id"])}

        return {"openings": list(openings.values()), "splits": splits, "best": [*map(show, best)], "worst": [*map(show, worst)]}

    def view(self, run: str) -> dict | None:
        """Everything the page needs. Secrets stay out until the run is over."""
        row = self.store.run(run)
        if row is None:
            return None
        nodes = [{**n, "feedback": n["feedback"] and json.loads(n["feedback"])} for n in self.store.nodes(run) if n["round"] >= HUMAN]
        over = row["status"] != "running"
        people = [{"idx": p["idx"], "name": p["secret"]["name"]} | ({"secret": p["secret"], "lim": p["lim"]} if over else {})
                  for p in self.store.people(run)[:PEOPLE]]
        results = self.results(run)
        gains = [x["after"] - x["before"] for x in results["splits"]]
        openings = sum(n["parent"] is None and n["round"] == 0 for n in nodes)
        return {
            **row, "paused": not over and run not in self.tasks, "can_ask": bool(self.live) and not row["demo"],
            "can_continue": row["status"] in ("stopped", "failed") and bool(row["demo"] or self.live),
            "people": people, "nodes": nodes, "openings": results["openings"],
            "splits": {"count": len(gains), "better": sum(g > 0.005 for g in gains)},
            "talks": {"finished": sum(n["status"] != "open" and n["round"] >= 0 for n in nodes),
                      "expected": (openings or PEOPLE * OPENINGS) + row["rounds"] * PEOPLE * 2 * ALTERNATIVES},
        }


def outcome(end: dict, s: Situation) -> str:
    if end["status"] == "agreed":
        return f"agreed at {s.money.show(end['value'])}" if s.money else "agreed"
    return {"left": "talk ended without agreement", "stalled": "ran out of time without agreement",
            "open": "still going"}.get(end["status"], "could not be finished")
