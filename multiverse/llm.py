"""One way to call Claude: typed answers, one retry, and a spending limit checked before each call."""

import asyncio
from dataclasses import dataclass

import anthropic
from pydantic import BaseModel, ValidationError


@dataclass(frozen=True)
class Price:  # dollars per million tokens
    input: float
    output: float
    cache_read: float


# https://platform.claude.com/docs/en/about-claude/pricing. Update here when prices change:
# the spending limit is only as right as this table.
PRICES = {
    "claude-opus-5-6": Price(4, 20, 0.20),
    "claude-sonnet-5-6": Price(2, 10, 0.10),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01),
    "claude-fable-5-2": Price(8, 40, 0.20),
    # Not offered as a main model; a declined request can fall back to these.
    "claude-opus-4-8": Price(5, 25, 0.50),
    "claude-sonnet-5": Price(2, 10, 0.20),
}
DEAREST = Price(*(max(getattr(p, f) for p in PRICES.values()) for f in ("input", "output", "cache_read")))
CACHE_WRITE = 1.25  # times the input price


class BudgetExceeded(Exception):
    pass


class AgentError(Exception):
    """This one call gave nothing usable. The rest of the run can carry on."""


class Budget:
    """Holds back each call's worst case before it starts, so parallel calls can't pass the limit.

    `keep` is set aside for the last step, so a run that hits its limit still gets a playbook.
    """

    def __init__(self, limit: float, spent: float = 0, keep: float = 0, on_spend=lambda dollars: None):
        self.limit, self.spent, self.keep, self.on_spend = limit, spent, keep, on_spend
        self.held = 0.0
        self._changed = asyncio.Event()

    async def reserve(self, worst: float, last_step: bool = False):
        limit = self.limit if last_step else self.limit - self.keep
        while self.spent + self.held + worst > limit:
            if self.held <= 1e-9:  # nothing in flight could free up room
                raise BudgetExceeded("The spending limit was reached.")
            self._changed.clear()
            await self._changed.wait()
        self.held += worst

    def settle(self, worst: float, actual: float):
        self.held = max(0.0, self.held - worst)
        self.spent += actual
        self.on_spend(actual)
        self._changed.set()


def cost(model: str, usage) -> float:
    """Dollars for one response. `iterations` lists every attempt when a fallback model stepped in."""
    total = 0.0
    for part in usage.iterations or [usage]:
        p = PRICES.get(getattr(part, "model", None) or model, DEAREST)
        total += part.input_tokens * p.input + part.output_tokens * p.output
        total += (part.cache_read_input_tokens or 0) * p.cache_read
        total += (part.cache_creation_input_tokens or 0) * p.input * CACHE_WRITE
    return total / 1e6


class Claude:
    def __init__(self, client: anthropic.AsyncAnthropic, model: str):
        if model not in PRICES:
            raise ValueError(f"No price is set for {model!r}, so its spending limit can't be enforced. "
                             f"Add it to PRICES in llm.py, or use one of: {', '.join(PRICES)}")
        self.client, self.model, self.price = client, model, PRICES[model]
        # Room for one playbook: 8,000 tokens out and about 15,000 in.
        self.keep = (self.price.output * 8_000 + self.price.input * CACHE_WRITE * 15_000) / 1e6

    def worst_case(self, chars: int, max_tokens: int) -> float:
        # Two bytes a token is well above real English; 1,000 covers the schema.
        return ((chars / 2 + 1_000) * self.price.input * CACHE_WRITE + max_tokens * self.price.output) / 1e6

    async def ask[T: BaseModel](self, budget: Budget, schema: type[T], system: str, lines: list[str], *,
                                max_tokens: int = 4_000, effort: str = "low", last_step: bool = False) -> T:
        request = dict(
            model=self.model, max_tokens=max_tokens, system=system,
            # One block per message, so each turn of a talk reuses the cached turns before it.
            messages=[{"role": "user", "content": [{"type": "text", "text": x} for x in lines]}],
            cache_control={"type": "ephemeral"},
            output_config={"effort": effort,
                           "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}},
        )
        if "haiku" not in self.model:  # Haiku has no server-side fallback
            request |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        worst = self.worst_case(sum(len(x.encode()) for x in [system, *lines]), max_tokens)

        for _ in range(2):
            await budget.reserve(worst, last_step)
            spent = worst  # if we never hear back, assume the call was billed in full
            try:
                response = await self.client.beta.messages.create(**request)
                spent = cost(self.model, response.usage)
            except anthropic.APIStatusError:
                spent = 0  # an error reply isn't billed
                raise
            finally:
                budget.settle(worst, spent)
            if response.stop_reason == "refusal":
                raise AgentError("The AI declined to answer this one.")
            if response.stop_reason == "end_turn":
                text = next((b.text for b in reversed(response.content) if b.type == "text"), "")
                try:
                    return schema.model_validate_json(text)
                except ValidationError:
                    pass
        raise AgentError("The AI gave an unusable answer twice.")
