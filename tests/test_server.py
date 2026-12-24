import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from multiverse.server import create_app, data_folder

RAISE = dict(you="A designer", them="My manager", goal="A 20% raise", facts=["I led the redesign"],
             money={"unit": "%", "today": 0, "target": 20})


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(create_app(tmp_path, pace=0.002), base_url="http://localhost") as client:
        yield client


def done(web, run):
    for _ in range(400):
        view = web.get(f"/api/runs/{run}").json()
        if view["status"] != "running":
            return view
        time.sleep(0.02)
    raise AssertionError("run never finished")


def test_whole_journey(web):
    assert web.get("/api/config").json()["demo"] is True
    created = web.post("/api/runs", json=RAISE)
    assert created.status_code == 201
    run = created.json()["id"]
    early = web.get(f"/api/runs/{run}").json()
    assert early["status"] == "running"
    assert "secret" not in str(early["people"]) and "lim" not in str(early["people"])

    view = done(web, run)
    assert view["status"] == "done" and view["playbook"] and view["people"][0]["secret"]["pressure"]
    assert web.get("/api/runs").json()[0] | {"created": 0} == {"id": run, "goal": "A 20% raise", "status": "done", "demo": 1, "created": 0}

    by = {n["id"]: n for n in view["nodes"]}
    assert all(n["offer"] >= by[n["parent"]]["offer"] for n in view["nodes"] if n["speaker"] == "you" and n["parent"]), "asked for less than was offered"
    node = next(n for n in view["nodes"] if n["speaker"] == "them" and n["status"] == "open")
    said = web.post(f"/api/runs/{run}/say", json={"person": node["person"], "parent": node["id"], "text": "Tell me more."})
    assert said.status_code == 200 and [n["speaker"] for n in said.json()] == ["you", "them"]
    blank = web.post(f"/api/runs/{run}/say", json={"person": 0, "parent": None, "text": " "})
    assert blank.status_code == 409 and blank.json()["detail"] == "Type something to say first."

    hint = lambda parent: web.post(f"/api/runs/{run}/hint", json={"person": node["person"], "parent": parent})
    assert hint(None).json()["say"] in [o["say"] for o in view["openings"]]
    assert hint(node["id"]).json()["say"] and hint(said.json()[0]["id"]).status_code == 409

    assert web.post(f"/api/runs/{run}/raise-limit").json() == {"budget": 6.0}


def test_stop(web):
    run = web.post("/api/runs", json=RAISE).json()["id"]
    assert web.post(f"/api/runs/{run}/stop").status_code == 204
    view = web.get(f"/api/runs/{run}").json()
    assert view["status"] == "stopped" and view["can_continue"]
    assert web.post(f"/api/runs/{run}/continue").status_code == 204
    view = done(web, run)
    assert view["status"] == "done" and view["talks"]["finished"] == 36 and not view["can_continue"]
    assert web.post(f"/api/runs/{run}/continue").status_code == 409


def test_delete_removes_everything(web, tmp_path):
    keep, gone = (web.post("/api/runs", json=RAISE).json()["id"] for _ in range(2))
    assert web.post(f"/api/runs/{gone}/delete").status_code == 204  # while it is still running
    assert web.get(f"/api/runs/{gone}").status_code == 404
    assert done(web, keep)["talks"]["finished"] == 36
    assert [r["id"] for r in web.get("/api/runs").json()] == [keep]
    for name, tables in (("multiverse.db", {"nodes": "run", "people": "run"}), ("steps.db", {"checkpoints": "thread_id", "writes": "thread_id"})):
        db = sqlite3.connect(tmp_path / name)
        for table, column in tables.items():
            assert db.execute(f"SELECT count(*) FROM {table} WHERE {column}=?", (gone,)).fetchone() == (0,), table
        db.close()


def test_feedback_is_not_faked_in_demo_mode(web):
    run = web.post("/api/runs", json=RAISE).json()["id"]
    view = done(web, run)
    assert not view["can_ask"]
    _, theirs = web.post(f"/api/runs/{run}/say", json={"person": 0, "parent": None, "text": "Hi"}).json()
    assert web.post(f"/api/runs/{run}/feedback", json={"node": theirs["id"]}).status_code == 409


@pytest.mark.parametrize("change", [
    {"goal": "  "}, {"goal": "x" * 5000}, {"rounds": 9}, {"budget": 0}, {"budget": 1000},
    {"money": {"unit": "%", "today": 5, "target": 5}}, {"money": {"unit": "%", "today": 0}},
])
def test_bad_input_is_explained(web, change):
    answer = web.post("/api/runs", json=RAISE | change)
    assert answer.status_code == 422 and answer.json()["detail"]


def test_infinite_numbers_are_refused(web):
    body = '{"you":"a","them":"b","goal":"c","money":{"unit":"%","today":0,"target":1e999}}'
    assert web.post("/api/runs", content=body, headers={"content-type": "application/json"}).status_code == 422


@pytest.mark.parametrize("call", ["get:", "post:/stop", "post:/raise-limit", "post:/say", "post:/feedback", "post:/continue", "post:/delete"])
def test_unknown_run_is_404(web, call):
    method, path = call.split(":")
    body = {"/say": {"json": {"person": 0, "parent": None, "text": "hi"}}, "/feedback": {"json": {"node": 1}}}.get(path, {})
    assert getattr(web, method)(f"/api/runs/nope{path}", **body).status_code == 404


def test_other_sites_cannot_use_it(web):
    assert web.get("/api/runs", headers={"host": "evil.example"}).status_code == 400
    forged = web.post("/api/runs", content='{"you":"a","them":"b","goal":"c"}', headers={"content-type": "text/plain"})
    assert forged.status_code == 422
    for site, status in (("cross-site", 403), ("same-site", 403), ("same-origin", 201), ("none", 201)):
        assert web.post("/api/runs", json=RAISE, headers={"sec-fetch-site": site}).status_code == status, site


def test_there_are_no_developer_pages(web):
    assert [web.get(x).status_code for x in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


def test_numbers_too_big_for_the_database_are_refused(web):
    run = web.post("/api/runs", json=RAISE).json()["id"]
    done(web, run)
    for path, body in (("say", {"person": 0, "parent": 2**64, "text": "Hi"}), ("hint", {"person": 0, "parent": 2**64}), ("feedback", {"node": 2**64})):
        assert web.post(f"/api/runs/{run}/{path}", json=body).status_code == 422


def test_data_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MULTIVERSE_DATA", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert data_folder() == tmp_path / "home" / ".conversation-multiverse"
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "multiverse.db").touch()
    assert data_folder() == Path("data")  # rehearsals made before are still found
    monkeypatch.setenv("MULTIVERSE_DATA", "elsewhere")
    assert data_folder() == Path("elsewhere")


def test_page_is_served_with_a_content_policy(web):
    page = web.get("/")
    assert page.status_code == 200 and "Conversation Multiverse" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert web.get("/static/app.js").headers["cache-control"] == "no-cache"
