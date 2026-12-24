import time

import pytest
from fastapi.testclient import TestClient

from multiverse.server import create_app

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

    node = next(n for n in view["nodes"] if n["speaker"] == "them" and n["status"] == "open")
    said = web.post(f"/api/runs/{run}/say", json={"person": node["person"], "parent": node["id"], "text": "Tell me more."})
    assert said.status_code == 200 and [n["speaker"] for n in said.json()] == ["you", "them"]
    blank = web.post(f"/api/runs/{run}/say", json={"person": 0, "parent": None, "text": " "})
    assert blank.status_code == 409 and blank.json()["detail"] == "Type something to say first."

    assert web.post(f"/api/runs/{run}/raise-limit").json() == {"budget": 6.0}


def test_stop(web):
    run = web.post("/api/runs", json=RAISE).json()["id"]
    assert web.post(f"/api/runs/{run}/stop").status_code == 204
    assert web.get(f"/api/runs/{run}").json()["status"] == "stopped"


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


@pytest.mark.parametrize("call", ["get:", "post:/stop", "post:/raise-limit", "post:/say"])
def test_unknown_run_is_404(web, call):
    method, path = call.split(":")
    body = {"json": {"person": 0, "parent": None, "text": "hi"}} if path == "/say" else {}
    assert getattr(web, method)(f"/api/runs/nope{path}", **body).status_code == 404


def test_other_sites_cannot_use_it(web):
    assert web.get("/api/runs", headers={"host": "evil.example"}).status_code == 400
    forged = web.post("/api/runs", content='{"you":"a","them":"b","goal":"c"}', headers={"content-type": "text/plain"})
    assert forged.status_code == 422


def test_page_is_served_with_a_content_policy(web):
    page = web.get("/")
    assert page.status_code == 200 and "Conversation Multiverse" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert web.get("/static/app.js").status_code == 200
