"""A whole rehearsal through the real Anthropic SDK, with a fake server on the other end."""

import json

import anthropic
import httpx2
import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from multiverse.agents import ClaudeAgents
from multiverse.demo import DemoAgents
from multiverse.engine import Engine, Refused
from multiverse.llm import Claude
from multiverse.models import NewRun
from multiverse.store import Store

RAISE = dict(you="A designer", them="My manager", goal="A 20% raise", money={"unit": "%", "today": 0, "target": 20})
LINE = {"tactic": "Ask", "say": "Could we do 5%?", "offer": 5}
ANSWERS = {
    "Cast": {"people": [dict.fromkeys(("name", "mood", "pressure", "moved_by", "put_off_by", "knows"), f"p{i}") for i in range(3)]},
    "Openings": {"lines": [LINE | {"say": f"Opening {i}"} for i in range(4)]},
    "Move": LINE | {"action": "accept"},
    "Review": {"turn": 0, "lesson": "Ask sooner.", "alternatives": [LINE, LINE]},
    "Feedback": {"worked": "You were clear.", "change": "You gave no reason.", "turn": 7, "say": "Could we talk about 5%?"},
    "Playbook": {"opening": {"say": "Hi", "when": "First", "warning": None}, "use": [], "avoid": [], "if_no": []},
    "Check": {"problems": []},
    "Verdict": {"why": "A real step.", "score": 50},
}


@pytest.fixture
async def make(tmp_path):
    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "steps.db")) as saver:
        def build(handler, talks=None):
            http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
            client = anthropic.AsyncAnthropic(api_key="test", base_url="https://fake.invalid", http_client=http, max_retries=0)
            return Engine(Store(tmp_path / "t.db"), saver, DemoAgents(),
                          ClaudeAgents(Claude(client, "claude-opus-5-6"), talks and Claude(client, talks)))

        yield build


def answer(request: httpx2.Request, out_tokens=200) -> httpx2.Response:
    body = json.loads(request.content)
    text = json.dumps(ANSWERS[body["output_config"]["format"]["schema"]["title"]])
    return httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "stop_reason": "end_turn",
        "stop_sequence": None, "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": 500, "output_tokens": out_tokens},
    })


async def test_full_rehearsal_with_the_real_sdk(make):
    seen = []

    def handler(request):
        seen.append(request)
        return answer(request)

    engine = make(handler)
    run = engine.start(NewRun(**RAISE))
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "done", view["error"]
    assert not view["demo"] and view["talks"]["finished"] == 36 and view["checked"]
    assert view["spent"] == pytest.approx(len(seen) * (500 * 4 + 200 * 20) / 1e6)
    assert "server-side-fallback" in seen[0].headers["anthropic-beta"]


async def test_the_many_simulated_talks_use_the_cheap_model(make):
    used = {}

    def handler(request):
        body = json.loads(request.content)
        used.setdefault(body["output_config"]["format"]["schema"]["title"], set()).add(body["model"])
        return answer(request, out_tokens=700)

    engine = make(handler, "claude-haiku-5-5")
    for money in (RAISE["money"], None):
        used.clear()
        run = engine.start(NewRun(**RAISE | {"money": money}))
        await engine.wait(run)
        view = engine.view(run)
        assert view["status"] == "done" and view["talks"]["finished"] == 36, view["error"]
        assert view["spent"] < view["budget"] * 0.5  # the default limit is enough
        assert {k for k, v in used.items() if v == {"claude-haiku-5-5"}} == ({"Move"} if money else {"Move", "Verdict"})
    used.clear()
    await engine.say(run, 0, None, "Hi")  # but your own practice doesn't
    assert set.union(*used.values()) == {"claude-opus-5-6"}


async def test_spending_never_passes_the_limit_and_a_playbook_still_comes(make):
    engine = make(lambda request: answer(request, out_tokens=3_900))  # close to the most a turn may use
    run = engine.start(NewRun(**RAISE, budget=1.5))
    await engine.wait(run)
    view = engine.view(run)
    assert 1.0 < view["spent"] <= 1.5
    assert view["status"] == "done" and view["playbook"], view["error"]


async def test_a_rejected_key_stops_the_run_with_a_clear_message(make):
    error = {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
    engine = make(lambda request: httpx2.Response(401, json=error))
    run = engine.start(NewRun(**RAISE))
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "failed" and "ANTHROPIC_API_KEY" in view["error"] and view["spent"] == 0


async def test_a_failed_run_goes_on_after_the_problem_is_fixed(make):
    broken = {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx2.Response(401, json=broken) if 20 <= calls < 40 else answer(request)

    engine = make(handler)
    run = engine.start(NewRun(**RAISE))
    await engine.wait(run)
    before = engine.view(run)
    assert before["status"] == "failed" and before["can_continue"] and 0 < len(before["nodes"])
    calls = 100
    engine.resume(run)
    await engine.wait(run)
    after = engine.view(run)
    assert after["status"] == "done" and after["error"] is None and after["talks"]["finished"] == 36
    assert [n["id"] for n in after["nodes"][:len(before["nodes"])]] == [n["id"] for n in before["nodes"]]


async def test_feedback_on_your_own_practice(make):
    engine = make(answer)
    run = engine.start(NewRun(**RAISE, rounds=0))
    await engine.wait(run)
    mine, theirs = await engine.say(run, 0, None, "I'd like 5% more.")
    said = await engine.feedback(run, theirs["id"])
    assert engine.view(run)["nodes"][-1]["feedback"] == said  # paid for, so kept
    assert said["worked"] and said["say"] and said["node"] == mine["id"]  # turn 7 doesn't exist, so your last line
    with pytest.raises(Refused):
        await engine.feedback(run, 1)  # not something you said


async def test_one_overloaded_moment_does_not_end_the_run(make):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls in (5, 6):
            return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})
        return answer(request)

    engine = make(handler)
    run = engine.start(NewRun(**RAISE, rounds=0))
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "done" and sum(n["status"] == "error" for n in view["nodes"]) == 2


async def test_restarting_without_a_key_pauses_the_run_instead_of_losing_it(make):
    engine = make(answer)
    run = engine.start(NewRun(**RAISE))
    await engine.close()
    live, engine.live = engine.live, None
    engine.resume_all()
    assert engine.view(run)["paused"] and engine.view(run)["status"] == "running"
    engine.live = live
    engine.resume_all()
    await engine.wait(run)
    view = engine.view(run)
    assert view["status"] == "done" and not view["paused"] and view["talks"]["finished"] == 36
