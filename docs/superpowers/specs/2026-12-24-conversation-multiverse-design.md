# Conversation Multiverse: design

**Status:** approved in conversation, 2026-12-24.

## Intent

A practice app for hard conversations (a raise, rent, a late-paying client). You describe the
situation. AI plays the other person, another AI plays you, and the same talk runs dozens of
times with different approaches. You see what worked, what backfired, and can step in yourself.

## What it does

- **Setup.** You enter who you are, who they are, what you want, and true facts you can use. For
  money talks, also the unit, where you are today, and your target.
- **People.** Three versions of the other person, each with a hidden mood, pressure and (for money)
  a hidden limit. Code picks the limits, not the AI, so the true best deal is always known.
- **Rehearsal.** A coach plays you without seeing any secret. Four openings are tried on all three
  people. A reviewer then finds the turn that mattered in the best and worst talk per person, and
  the talk splits there to try two different lines. Two rounds of that gives 36 conversations.
- **Live tree.** Every message is a point on a tree that grows as you watch. Click one to read it.
- **Step in.** Type your own reply at any point and the other person answers.
- **Playbook.** Best opening, lines to use, lines that backfired, what to say if they say no.
- **Scorecard.** A command that measures the coach with and without the playbook, on new people it
  never rehearsed with.

## Rules

- Score for money talks: `(deal - today) / (hidden limit - today)`, kept within 0 to 1. No deal is 0.
  Other talks are scored by an AI judge, and the page says so.
- The other person may never agree past their hidden limit. Code enforces it.
- No lying or threats. Agents may use only the facts given. A checker reviews the playbook, sends
  it back once, and anything still doubtful is shown with a warning.
- Every run has a spending limit. No new AI call starts if its worst case could pass the limit.
- A run interrupted by a crash or restart carries on where it stopped.
- Without an API key the app runs in demo mode with canned lines, clearly labelled as not AI.

## Not doing

Accounts, hosting, voice, reading real messages, or predicting what a real person will do.

## Approaches considered

1. **LangGraph runs the search, SQLite holds the tree (picked).** Any point can be split by adding
   a child row. Restarting is simple because unfinished talks can be read back from the tree.
2. **LangGraph checkpoints are the tree.** Uses its built-in time travel, but the page would have to
   rebuild the tree from internal checkpoint data, and parallel splits from one point can clash.
3. **Plain asyncio, no framework.** Least code, but restart, fan-out and loops become ours to write.

## Builder's calls

- The official Anthropic SDK is called directly inside LangGraph nodes. Default model is Claude Opus
  5.6, changeable with `MULTIVERSE_MODEL`.
- Python 3.12+, FastAPI, SQLite, and a page in plain HTML, CSS and JavaScript with no build step.
- It listens on localhost only. There is no login, so it should not be put on the internet as is.
