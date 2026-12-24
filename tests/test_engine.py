import asyncio

import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from multiverse.demo import DemoAgents
from multiverse.engine import Engine, Refused
from multiverse.llm import AgentError, BudgetExceeded
from multiverse.models import Check, Move, NewRun, Problem
from multiverse.store import HUMAN, Store

RAISE = dict(you="A designer", them="My manager", goal="A 20% raise", facts=["I led the redesign"],
             money={"unit": "%", "today": 0, "target": 20})
RENT = dict(you="A tenant", them="My landlord", goal="Lower rent", facts=["I always pay on time"],
            money={"unit": "$", "today": 2000, "target": 1700})
CHAT = dict(you="A son", them="My father", goal="His blessing to change careers")


@pytest.fixture
async def make(tmp_path):
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "steps.db")) as saver:
        engines = []

        def build(agents=None):
            engine = Engine(Store(tmp_path / "t.db"), saver, demo=agents or DemoAgents())
            engines.append(engine)
            return engine

        yield build
        for e in engines:
            await e.close()


async def finish(engine, situation, **options):
    run = engine.start(NewRun(**situation, **options))
    await engine.wait(run)
    return run


@pytest.mark.parametrize("situation", [RAISE, RENT, CHAT])
async def test_full_run_plays_36_talks_and_writes_a_playbook(make, situation):
    engine = make()
    view = engine.view(await finish(engine, situation))
    assert view["status"] == "done", view["error"]
    assert view["talks"] == {"finished": 36, "expected": 36}
    ends = [n for n in view["nodes"] if n["status"] != "open"]
    assert len(ends) == 36 and all(0 <= n["score"] <= 1 for n in ends)
    assert len({round(n["score"], 2) for n in ends}) > 3, "talks should not all end the same way"
    assert view["playbook"]["opening"]["say"] and view["checked"]


async def test_no_deal_ever_passes_a_hidden_limit(make):
    engine = make()
    for situation, worse in ((RAISE, lambda v, lim: v <= lim), (RENT, lambda v, lim: v >= lim)):
        view = engine.view(await finish(engine, situation))
        limits = {p["idx"]: p["lim"] for p in view["people"]}
        deals = [n for n in view["nodes"] if n["status"] == "agreed"]
        assert deals and all(worse(n["value"], limits[n["person"]]) for n in deals)


async def test_restart_in_the_middle_loses_and_repeats_nothing(make):
    engine = make(DemoAgents(pace=0.003))
    run = engine.start(NewRun(**RAISE))
    for _ in range(3):  # interrupt at three different points
        await asyncio.sleep(0.12)
        await engine.close()
        engine = make(DemoAgents(pace=0.003))
        engine.resume_all()
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "done" and view["talks"]["finished"] == 36
    # Rehearsal messages only branch where a split was made on purpose.
    same_round = {}
    for n in view["nodes"]:
        if n["parent"]:
            same_round.setdefault((n["parent"], n["round"]), []).append(n["id"])
    parents = {n["id"]: n for n in view["nodes"]}
    assert all(len(kids) == 1 for (p, r), kids in same_round.items() if parents[p]["round"] == r)


async def test_restart_between_two_steps_does_not_look_like_the_end(tmp_path):
    """All talks of a round are over, but LangGraph hasn't saved the next step yet."""

    class SlowSaver(AsyncSqliteSaver):
        async def aput(self, *args):
            await asyncio.sleep(0.05)
            return await super().aput(*args)

    async with SlowSaver.from_conn_string(str(tmp_path / "steps.db")) as saver:
        engine = Engine(Store(tmp_path / "t.db"), saver, demo=DemoAgents())
        run = engine.start(NewRun(**RAISE))
        while not engine.view(run)["talks"]["finished"] or engine.store.unfinished(run):
            await asyncio.sleep(0.001)
        await engine.close()
        assert engine.view(run)["talks"]["finished"] == 12
        engine.resume_all()
        await engine.wait(run)
        view = engine.view(run)
        assert view["talks"]["finished"] == 36 and view["playbook"]


class Yes(DemoAgents):
    """Always agrees, whatever it was told."""

    notes = []

    async def reply(self, budget, s, person, talk, note):
        self.notes.append(note)
        return Move(tactic="yes", say="Sure, done.", offer=999, action="accept")


async def test_agreeing_past_the_limit_is_asked_again_then_voided(make):
    agents = Yes()
    engine = make(agents)
    run = await finish(engine, RAISE, rounds=0)
    voided = [n for n in engine.view(run)["nodes"] if n["status"] == "void"]
    assert voided and all(n["score"] is None for n in voided)
    assert any("limit" in n for n in agents.notes)


class RunsOut(DemoAgents):
    calls = 0

    async def coach(self, *args):
        self.calls += 1
        if self.calls > 12:
            raise BudgetExceeded("The spending limit was reached.")
        return await super().coach(*args)


async def test_hitting_the_limit_still_gives_a_playbook(make):
    engine = make(RunsOut())
    view = engine.view(await finish(engine, RAISE))
    assert view["status"] == "done" and view["playbook"]
    assert any(n["status"] == "stopped" for n in view["nodes"])


class Picky(DemoAgents):
    rewrites = 0

    async def playbook(self, budget, s, results, problems):
        self.rewrites += bool(problems)
        return await super().playbook(budget, s, results, problems)

    async def check(self, budget, s, lines):
        return Check(problems=[Problem(number=0, reason="Not in the facts."), Problem(number=99, reason="?")])


class Offline(DemoAgents):
    down = True

    async def reply(self, *args):
        if self.down:
            raise AgentError("The connection dropped.")
        return await super().reply(*args)


async def test_continue_replays_talks_that_were_cut_short(make):
    agents = Offline()
    engine = make(agents)
    run = await finish(engine, RAISE)
    view = engine.view(run)
    assert view["status"] == "failed" and "connection dropped" in view["error"] and view["can_continue"]
    agents.down = False
    engine.resume(run)
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "done" and view["talks"]["finished"] == 36
    assert all(n["score"] is not None for n in view["nodes"] if n["status"] != "open")


async def test_continue_after_a_stop_at_any_point_still_plays_every_round(make):
    engine = make(DemoAgents(pace=0.002))
    run = engine.start(NewRun(**RAISE))
    for _ in range(4):
        await asyncio.sleep(0.09)
        await engine.stop(run)
        if engine.store.run(run)["status"] == "stopped":
            engine.resume(run)
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "done" and view["talks"]["finished"] == 36
    assert {n["round"] for n in view["nodes"]} == {0, 1, 2}


async def test_a_year_is_not_taken_as_an_offer(make):
    engine = make()
    run = await finish(engine, RENT, rounds=0)
    _, theirs = await engine.say(run, 0, None, "I moved in back in 2021, and I still love it here in 2026.")
    assert theirs["status"] == "open" and theirs["offer"] <= 2000


async def test_doubtful_playbook_is_rewritten_once_then_shown_with_a_warning(make):
    agents = Picky()
    engine = make(agents)
    view = engine.view(await finish(engine, RAISE, rounds=0))
    assert agents.rewrites == 1
    assert view["playbook"]["opening"]["warning"] == "Not in the facts."


class Broken(DemoAgents):
    async def reply(self, *args):
        raise AgentError("The AI gave an unusable answer twice.")


async def test_when_every_talk_fails_the_run_says_why(make):
    engine = make(Broken())
    view = engine.view(await finish(engine, RAISE, rounds=0))
    assert view["status"] == "failed" and "unusable answer" in view["error"]


async def test_stop_ends_the_run_and_it_stays_stopped(make):
    engine = make(DemoAgents(pace=0.01))
    run = engine.start(NewRun(**RAISE))
    await asyncio.sleep(0.1)
    await engine.stop(run)
    assert engine.view(run)["status"] == "stopped"
    engine.resume_all()
    assert engine.view(run)["status"] == "stopped" and not engine.tasks


async def test_stepping_in(make):
    engine = make()
    run = await finish(engine, RAISE, rounds=0)
    view = engine.view(run)
    middle = next(n for n in view["nodes"] if n["speaker"] == "them" and n["status"] == "open")
    mine, theirs = await engine.say(run, middle["person"], middle["id"], "  What would you need to see?  ")
    assert mine["say"] == "What would you need to see?" and mine["parent"] == middle["id"]
    assert theirs["speaker"] == "them" and theirs["parent"] == mine["id"] and theirs["round"] == HUMAN
    first, _ = await engine.say(run, 1, None, "Hi, do you have a minute?")
    assert first["parent"] is None and first["person"] == 1
    assert engine.view(run)["talks"] == view["talks"], "practice doesn't count as rehearsal"


async def test_stepping_in_is_refused_when_it_makes_no_sense(make):
    engine = make()
    run = await finish(engine, RAISE, rounds=0)
    nodes = engine.view(run)["nodes"]
    over = next(n for n in nodes if n["status"] != "open")
    yours = next(n for n in nodes if n["speaker"] == "you" and n["status"] == "open")
    other = await finish(engine, RAISE, rounds=0)
    elsewhere = next(n for n in engine.view(other)["nodes"] if n["speaker"] == "them" and n["status"] == "open")
    for person, parent, text in [(0, over["id"], "hi"), (0, yours["id"], "hi"), (0, 10**9, "hi"),
                                 (0, elsewhere["id"], "hi"), (77, None, "hi"), (0, None, "   ")]:
        with pytest.raises(Refused):
            await engine.say(run, person, parent, text)


async def test_exam_uses_new_people_and_leaves_the_rehearsal_alone(make):
    engine = make()
    run = await finish(engine, RAISE, rounds=0)
    before = engine.view(run)
    pairs = await engine.exam(run, 2)
    assert len(pairs) == 2 and all(0 <= a <= 1 and 0 <= b <= 1 for a, b in pairs)
    after = engine.view(run)
    assert after["talks"] == before["talks"] and after["people"] == before["people"]
