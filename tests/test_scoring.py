import pytest

from multiverse.models import Money
from multiverse.scoring import deal_score, hidden_limits, within_limit

RAISE = Money(unit="%", today=0, target=20)
RENT = Money(unit="$", today=2000, target=1700)  # lower is better


def test_score_is_share_of_the_best_possible_deal():
    assert deal_score(RAISE, 16, 8) == 0.5
    assert deal_score(RAISE, 16, 16) == 1
    assert deal_score(RENT, 1800, 1900) == 0.5


def test_score_is_kept_between_zero_and_one():
    assert deal_score(RAISE, 16, -5) == 0
    assert deal_score(RENT, 1800, 2100) == 0
    assert deal_score(RENT, 1800, 1700) == 1


@pytest.mark.parametrize("money", [RAISE, RENT, Money(unit="₹", today=-5, target=3)])
def test_limits_are_better_than_today_and_all_different(money):
    limits = hidden_limits(money, 4, "seed")
    assert len(set(limits)) == 4
    assert all((x - money.today) * (money.target - money.today) > 0 for x in limits)
    assert limits == hidden_limits(money, 4, "seed")
    assert limits != hidden_limits(money, 4, "other seed")


def test_small_ranges_still_leave_room_for_a_deal():
    limits = hidden_limits(Money(unit="$", today=1.0, target=1.05), 3, "s")
    assert all(x > 1.0 for x in limits) and len(set(limits)) == 3


def test_within_limit_works_in_both_directions():
    assert within_limit(RAISE, 16, 16) and not within_limit(RAISE, 16, 16.5)
    assert within_limit(RENT, 1800, 1800) and not within_limit(RENT, 1800, 1790)
