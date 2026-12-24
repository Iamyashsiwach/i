"""Hidden limits and deal scores for money talks. Works whether higher or lower is better."""

import math
import random

from .models import Money


def hidden_limits(money: Money, n: int, seed: str) -> list[float]:
    """The furthest each person could go: from about half your target to a little past it."""
    rng = random.Random(seed)
    span = money.target - money.today
    step = 10 ** (math.floor(math.log10(abs(span))) - 1)
    shares = [0.5 + 0.7 * i / max(n - 1, 1) + rng.uniform(-0.04, 0.04) for i in range(n)]
    rng.shuffle(shares)
    # Round away from today, on the span itself, so tiny ranges still leave room for a deal.
    return [round(money.today + math.ceil(s * abs(span) / step) * step * (1 if span > 0 else -1), 10) for s in shares]


def deal_score(money: Money, limit: float, deal: float) -> float:
    return min(1.0, max(0.0, (deal - money.today) / (limit - money.today)))


def within_limit(money: Money, limit: float, deal: float) -> bool:
    direction = 1 if money.target > money.today else -1
    return (deal - limit) * direction <= abs(money.target - money.today) * 1e-6
