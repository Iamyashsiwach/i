from multiverse.scorecard import run_scorecard, table


async def test_scorecard_compares_with_and_without_rehearsal(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIVERSE_DEMO", "1")
    report = await run_scorecard(tmp_path, people=2, rounds=0, budget=3)
    assert len(report["scenarios"]) == 3 and report["demo"]
    assert all(len(s["pairs"]) == 2 for s in report["scenarios"])
    assert report["pairs"] == 6 and 0 <= report["without"] <= 1 and 0 <= report["with"] <= 1
    text = table(report)
    assert "Without" in text and "With" in text and "canned lines" in text
