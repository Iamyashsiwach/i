"""Does rehearsing help? Scores the coach with and without its playbook, on people it never met.

    uv run python -m multiverse.scorecard --budget 10

Money talks only, because there the best possible deal is known and no AI has to judge the result.
"""

import argparse
import asyncio
import json
import tempfile
import time
from pathlib import Path
from statistics import mean

from .models import NewRun
from .server import open_engine

SCENARIOS = {
    "Raise": dict(
        you="A product designer, three years on the team", them="My manager, who is fair but always busy",
        goal="A 20% raise at my yearly review", money={"unit": "%", "today": 0, "target": 20},
        facts=["I led the redesign that shipped in June", "Support tickets fell by a third after it launched",
               "My pay hasn't changed in two years"]),
    "Rent": dict(
        you="A tenant for four years", them="My landlord, who owns two flats and handles them alone",
        goal="Lower my rent when the lease renews", money={"unit": "$", "today": 2000, "target": 1700},
        facts=["I have never paid late", "I fixed the kitchen tap myself", "I'm happy to sign for two years"]),
    "Freelance rate": dict(
        you="A freelance video editor", them="A returning client who runs a small studio",
        goal="Raise my day rate from $400 to $550", money={"unit": "$", "today": 400, "target": 550},
        facts=["I delivered their last four projects on time", "My rate has been the same for three years",
               "I'm booked for the next six weeks"]),
}


async def run_scorecard(data: Path, people: int, rounds: int, budget: float) -> dict:
    rows, started = [], time.monotonic()
    async with open_engine(data) as engine:
        for name, scenario in SCENARIOS.items():
            share = budget / len(SCENARIOS)
            run = engine.start(NewRun(**scenario, rounds=rounds, budget=share * 0.75))
            await engine.wait(run)
            engine.raise_budget(run, share * 0.25)  # kept apart so rehearsing can't use up the test's money
            row = engine.store.run(run)
            if row["status"] != "done":
                raise SystemExit(f"{name}: the rehearsal didn't finish. {row['error']}")
            pairs = await engine.exam(run, people)
            rows.append({"name": name, "pairs": pairs, "cost": engine.store.run(run)["spent"]})
        model = engine.live.ai.model if engine.live else None
    pairs = [p for r in rows for p in r["pairs"]]
    if not pairs:
        raise SystemExit("No test conversation could be scored. Try a higher --budget.")
    return {
        "demo": model is None, "model": model, "scenarios": rows, "pairs": len(pairs),
        "without": mean(a for a, _ in pairs), "with": mean(b for _, b in pairs),
        "better": sum(b > a for a, b in pairs), "worse": sum(b < a for a, b in pairs),
        "cost": sum(r["cost"] for r in rows), "seconds": time.monotonic() - started,
    }


def table(r: dict) -> str:
    lines = [f"{'':16}{'Without':>9}{'With':>9}   New people"]
    for s in r["scenarios"]:
        if s["pairs"]:
            a, b = (mean(p[i] for p in s["pairs"]) for i in (0, 1))
            lines.append(f"{s['name']:16}{a:>9.0%}{b:>9.0%}   {len(s['pairs'])}")
        else:
            lines.append(f"{s['name']:16}{'-':>9}{'-':>9}   0 (ran out of budget)")
    lines += [f"{'Average':16}{r['without']:>9.0%}{r['with']:>9.0%}   {r['pairs']}", "",
              f"100% is the best deal that was possible. The playbook did better with {r['better']} people, "
              f"worse with {r['worse']}, the same with {r['pairs'] - r['better'] - r['worse']}.",
              f"Cost ${r['cost']:.2f}, took {r['seconds'] / 60:.1f} minutes."]
    if r["demo"]:
        lines.append("Demo mode: these are canned lines, so the numbers say nothing about whether rehearsing helps.")
    elif r["pairs"] < 30:
        lines.append("That is a small sample. Use --people 10 or more before trusting a difference.")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description="Measure whether rehearsing improves the coach's results.")
    p.add_argument("--budget", type=float, default=10, help="most to spend in total, in US dollars (2 to 150)")
    p.add_argument("--people", type=int, default=4, help="new people to test per scenario")
    p.add_argument("--rounds", type=int, choices=(0, 1, 2), default=2)
    p.add_argument("--out", type=Path, help="also save the results as JSON")
    a = p.parse_args()
    if not 2 <= a.budget <= 150 or a.people < 1:
        p.error("--budget must be 2 to 150 and --people at least 1")
    with tempfile.TemporaryDirectory() as data:
        report = asyncio.run(run_scorecard(Path(data), a.people, a.rounds, a.budget))
    if a.out:
        a.out.write_text(json.dumps(report, indent=2))
    print(table(report))


if __name__ == "__main__":
    main()
