# Conversation Multiverse Implementation Plan

> **For agentic workers:** executed inline, task by task, test first (superpowers:executing-plans).

**Goal:** A local web app that rehearses a hard conversation across 36 branching simulations and
returns a playbook.

**Architecture:** A LangGraph graph drives the search (cast, open, play, review, write, check). Every
message is a row in a SQLite tree, which is the source of truth. Agents sit behind one interface with
two implementations: Claude and a rule-based demo.

**Tech Stack:** Python 3.12+, LangGraph, Anthropic SDK, FastAPI, SQLite, plain HTML/CSS/JS, pytest.

**Spec:** `docs/superpowers/specs/2026-12-24-conversation-multiverse-design.md`

## Global Constraints

- 3 people, 4 openings, 2 rounds, 2 lines reviewed per person per round, 2 alternatives each = 36 talks.
- At most 6 exchanges per talk.
- Coach, openings, review and playbook calls take no person argument, so they cannot see a secret.
- Default spending limit $5, allowed range $0.50 to $50.
- Text from people or models reaches the page through `textContent` only.
- Server binds to 127.0.0.1.

## Review Focus

- Lower-is-better goals (rent): scoring and limits must work downward.
- The other person "agrees" past their hidden limit: ask again once, then void the talk.
- Server restarts mid-run: no duplicated or lost talks.
- Several calls in flight near the spending limit: they wait, and the limit holds.
- Stepping in at a finished talk, a missing point, or with blank text: a clear refusal, no crash.

## Files

| File | Job |
|---|---|
| `multiverse/models.py` | Input and agent output types |
| `multiverse/scoring.py` | `hidden_limits(money, n, seed) -> list[float]`, `deal_score(money, limit, deal) -> float`, `within_limit(money, limit, deal) -> bool` |
| `multiverse/store.py` | `Store`: runs, people, nodes, `path(id)`, `unfinished(run)` |
| `multiverse/llm.py` | `Budget`, `Claude.ask(budget, schema, system, lines, ...)`, prices |
| `multiverse/agents.py` | `ClaudeAgents`: cast, openings, coach, reply, review, judge, playbook, check |
| `multiverse/demo.py` | `DemoAgents`: same methods, canned lines |
| `multiverse/engine.py` | `Engine`: graph, `start`, `resume_all`, `stop`, `say`, `exam`, `view` |
| `multiverse/server.py` | HTTP API and static page |
| `multiverse/scorecard.py` | With and without rehearsal, printed as a table |
| `multiverse/static/` | The page |

## Tasks

### Task 1: Scoring and tree store
- [ ] Tests: raise and rent scores (`deal_score` 0, 0.5, 1, clamped); limits always on the target's
  side and different per person; `within_limit` both directions; `path` returns root to leaf;
  `unfinished` ignores finished talks and human replies.
- [ ] Implement `models.py`, `scoring.py`, `store.py`. Run `pytest`. Commit.

### Task 2: Agents and spending limit
- [ ] Tests, against a fake SDK client: cost from usage including fallback attempts; a call is refused
  when its worst case passes the limit; a call waits while others are in flight; bad output is retried
  once and still charged; refusal raises; no secret text appears in any coach, review or playbook prompt.
- [ ] Implement `llm.py`, `agents.py`, `demo.py`. Run `pytest`. Commit.

### Task 3: Engine
- [ ] Tests with demo agents: a full run makes 36 finished talks and a playbook; a cancelled run resumes
  to exactly 36; an over-limit "yes" is asked again then voided; a small budget still gives a playbook;
  a flagged playbook is rewritten once, then warned; `say` refusals.
- [ ] Implement `engine.py`. Run `pytest`. Commit.

### Task 4: API and page
- [ ] Tests: create, view, say, stop, raise limit, bad input gives 422, unknown run gives 404, secrets are
  absent until the run ends.
- [ ] Implement `server.py` and `static/`. Check in a real browser, desktop and phone width. Commit.

### Task 5: Scorecard and README
- [ ] Test: the scorecard uses only new people and reports both scores for each.
- [ ] Implement `scorecard.py`, write `README.md`. Commit.
