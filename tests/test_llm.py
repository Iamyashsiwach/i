import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from multiverse.agents import ClaudeAgents
from multiverse.llm import AgentError, Budget, BudgetExceeded, Claude, cost
from multiverse.models import Move, Secret, Situation

RESULTS = {"openings": [], "splits": [], "best": [], "worst": []}
GOOD = json.dumps({"tactic": "ask", "say": "Hello", "offer": None, "action": "talk"})


def usage(inp=1000, out=100, read=0, write=0, **more):
    return NS(input_tokens=inp, output_tokens=out, cache_read_input_tokens=read,
              cache_creation_input_tokens=write, iterations=None, **more)


def reply(text=GOOD, stop="end_turn", use=None):
    return NS(stop_reason=stop, content=[NS(type="thinking"), NS(type="text", text=text)], usage=use or usage())


class FakeClient:
    """Stands in for AsyncAnthropic and records every request."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.beta = NS(messages=NS(create=self.create))

    async def create(self, **request):
        self.requests.append(request)
        out = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(out, BaseException):
            raise out
        return out


def claude(*replies, model="claude-opus-5-6"):
    return Claude(FakeClient(*replies), model)


def test_cost_counts_cache_use_and_every_fallback_attempt():
    assert cost("claude-opus-5-6", usage(1_000_000, 0)) == pytest.approx(4)
    assert cost("claude-opus-5-6", usage(0, 1_000_000)) == pytest.approx(20)
    assert cost("claude-opus-5-6", usage(0, 0, read=1_000_000)) == pytest.approx(0.2)
    assert cost("claude-opus-5-6", usage(0, 0, write=1_000_000)) == pytest.approx(5)
    both = usage(0, 0)
    both.iterations = [NS(**vars(usage(0, 1_000_000)), model="claude-opus-5-6"),
                       NS(**vars(usage(0, 1_000_000)), model="claude-opus-4-8")]
    assert cost("claude-opus-5-6", both) == pytest.approx(45)


def test_unknown_model_is_refused_because_its_price_is_unknown():
    with pytest.raises(ValueError, match="price"):
        claude(reply(), model="some-other-model")


async def test_call_is_not_made_when_it_could_pass_the_limit():
    ai, budget = claude(reply()), Budget(limit=0.01)
    with pytest.raises(BudgetExceeded):
        await ai.ask(budget, Move, "system", ["hi"])
    assert ai.client.requests == [] and budget.spent == 0


async def test_calls_wait_for_each_other_and_the_limit_holds():
    budget, order = Budget(limit=1.0), []

    async def call(i):
        await budget.reserve(0.6)
        order.append(i)
        await asyncio.sleep(0.01)
        budget.settle(0.6, 0.3)

    results = await asyncio.gather(*(call(i) for i in range(3)), return_exceptions=True)
    # One at a time: 0.3 spent, then 0.6 more could fit once (0.9). The third could reach 1.2.
    assert order == [0, 1] and isinstance(results[2], BudgetExceeded)
    assert budget.spent == pytest.approx(0.6)


async def test_kept_back_money_is_only_for_the_last_step():
    budget = Budget(limit=1.0, keep=0.5)
    with pytest.raises(BudgetExceeded):
        await budget.reserve(0.6)
    await budget.reserve(0.6, last_step=True)


@pytest.mark.parametrize("bad", [reply("{oops"), reply("", stop="schema_enforcement_failed"), reply(stop="max_tokens")])
async def test_bad_output_is_retried_once_and_still_charged(bad):
    ai, budget = claude(bad, reply()), Budget(limit=5)
    assert (await ai.ask(budget, Move, "s", ["hi"])).say == "Hello"
    assert budget.spent == pytest.approx(2 * cost("claude-opus-5-6", usage()))
    ai = claude(bad)
    with pytest.raises(AgentError):
        await ai.ask(Budget(limit=5), Move, "s", ["hi"])
    assert len(ai.client.requests) == 2


async def test_refusal_is_reported_not_retried():
    ai = claude(reply("", stop="refusal"))
    with pytest.raises(AgentError, match="declined"):
        await ai.ask(Budget(limit=5), Move, "s", ["hi"])
    assert len(ai.client.requests) == 1


async def test_a_cancelled_call_is_charged_at_its_worst_case():
    ai, budget = claude(asyncio.CancelledError()), Budget(limit=5)
    with pytest.raises(asyncio.CancelledError):
        await ai.ask(budget, Move, "s", ["hi"])
    assert budget.spent > 0.05 and budget.held == 0


async def test_haiku_is_not_sent_fallbacks():
    ai = claude(reply(), model="claude-haiku-5-5")
    await ai.ask(Budget(limit=5), Move, "s", ["hi"])
    assert "fallbacks" not in ai.client.requests[0]


async def test_secrets_only_reach_the_person_and_the_judge():
    secret = Secret(name="Asha", mood="ZEBRA1", pressure="ZEBRA2", moved_by="ZEBRA3", put_off_by="ZEBRA4", knows="ZEBRA5")
    s = Situation(you="me", them="boss", goal="a big raise", facts=["I shipped the app"],
                  money={"unit": "%", "today": 0, "target": 37})
    talk = [{"speaker": "you", "say": "hi", "offer": None}, {"speaker": "them", "say": "hello", "offer": None}]

    async def sent(method, *args):
        ai = claude(reply("{}"))
        with pytest.raises(AgentError):  # "{}" fits no schema; only the request matters here
            await getattr(ClaudeAgents(ai), method)(Budget(limit=5), s, *args)
        request = ai.client.requests[0]
        return request["system"] + json.dumps(request["messages"])

    for method, args in {"openings": (4,), "coach": (talk, None), "review": (talk, "no deal", 2),
                         "playbook": (RESULTS, []), "check": (["line"],)}.items():
        assert "ZEBRA" not in await sent(method, *args), method
    person = {"secret": secret.model_dump(), "lim": 13.0}
    shown = await sent("reply", person, talk, "")
    assert "ZEBRA2" in shown and "13" in shown
    # And it works the other way: the other person can't see your target, plan or facts.
    assert "big raise" not in shown and "37" not in shown and "shipped the app" not in shown
