"""The phone demo: its in-page server must keep the same promises as the real one."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PHONE = Path(__file__).parent.parent / "phone"
CHECK = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"), code = fs.readFileSync(process.argv[1], "utf8");
const saved = {};
const open = (pace = 1) => {
  const c = vm.createContext({ PACE: pace, setTimeout, console, structuredClone, Response, fetch: () => assert.fail("went online"),
    amount: (x, unit) => x + unit, localStorage: { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; } } });
  vm.runInContext(code, c);
  return async (path, body) => {
    const r = await c.fetch("/api" + path, body && { body: JSON.stringify(body) });
    return { status: r.status, data: await r.json() };
  };
};
const until = async (api, id, ok) => { for (;;) { const { data } = await api("/runs/" + id); if (ok(data)) return data; await new Promise((r) => setTimeout(r, 2)); } };
const base = { you: "me", them: "you", goal: "more", facts: [], rounds: 2 };
const over = (v) => v.status !== "running";
(async () => {
  let api = open();
  for (const money of [{ unit: "%", today: 0, target: 20 }, { unit: "$", today: 2000, target: 1700 }, null]) {
    const { data: { id } } = await api("/runs", { ...base, money });
    assert(!("lim" in ((await until(api, id, (v) => v.people.length)).people[0])), "secrets shown too early");
    const v = await until(api, id, over);
    assert.equal(v.status, "done"); assert.equal(v.talks.finished, 36); assert.equal(v.splits.count, 24); assert(v.playbook.opening.say);
    for (const n of v.nodes) {
      if (n.status === "open") continue;
      assert(n.score >= 0 && n.score <= 1);
      if (money && n.status === "agreed") assert((n.value - v.people[n.person].lim) * Math.sign(money.target - money.today) <= 1e-9, "past the hidden limit");
    }
    const over_ = v.nodes.find((n) => n.status === "agreed");
    assert.equal((await api(`/runs/${id}/say`, { person: over_.person, parent: over_.id, text: "Hi" })).status, 409);
    const [mine, theirs] = (await api(`/runs/${id}/say`, { person: 0, parent: null, text: "Hello, could we talk?" })).data;
    assert(theirs.parent === mine.id && theirs.say);
    assert.equal((await api("/runs/" + id)).data.talks.finished, 36);  // yours don't change the rehearsal's count
  }
  assert.equal((await api("/runs", { ...base, goal: "  " })).status, 422);
  assert.equal((await api("/runs", { ...base, money: { unit: "%", today: 5, target: 5 } })).status, 422);
  assert.equal((await api("/runs/nope")).status, 404);

  // Close the page halfway, open it again: same rehearsal, still 36 talks.
  api = open(4);
  const { data: { id } } = await api("/runs", { ...base, money: null });
  await until(api, id, (v) => v.talks.finished >= 15);
  const frozen = saved["conversation-multiverse"];
  await api(`/runs/${id}/stop`, {});
  await new Promise((r) => setTimeout(r, 20));
  assert.equal((await api("/runs/" + id)).data.status, "stopped");
  saved["conversation-multiverse"] = frozen;
  const v = await until(open(), id, over);
  assert.equal(v.status, "done"); assert.equal(v.talks.finished, 36); assert.equal(v.splits.count, 24);
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_the_page_can_run_a_whole_rehearsal_by_itself():
    done = subprocess.run(["node", "-e", CHECK, str(PHONE / "local.js")], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "ok", done.stderr


def test_the_built_page_needs_nothing_from_outside(tmp_path):
    out = tmp_path / "demo.html"
    subprocess.run([sys.executable, str(PHONE / "build.py"), str(out)], check=True)
    page = out.read_text()
    assert page.startswith("<!doctype html>") and "/static/" not in page and "ANTHROPIC_API_KEY</code>" not in page
    assert not re.search(r"""(src|href)=["'](?!#)""", page)
