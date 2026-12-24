# Conversation Multiverse

Practice a hard conversation before you have it for real.

You describe the situation, such as asking for a raise. AI plays the other person, another AI plays you,
and they have that talk up to 36 times with different approaches. You see which ones worked, which ones
backfired, and you can step in at any point and try your own words, ask for a line if you are stuck, then ask how you
did. At the end you get a one-page playbook.

![The conversation tree, with one talk opened on the right](docs/screenshot.png)

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also fetches Python if you don't have it.

```bash
uv run python -m multiverse.server
```

Open http://127.0.0.1:8000. Without an API key it starts in **demo mode**: canned lines, no AI, no cost.

For real rehearsals, connect it to Claude in one of these ways and restart:

```bash
ant auth login && export MULTIVERSE_DEMO=0   # ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
export ANTHROPIC_API_KEY=your-key            # or use an API key
```

| Setting | What it does |
|---|---|
| `MULTIVERSE_MODEL` | Which Claude model to use. Default `claude-opus-5-6`. `claude-sonnet-5-6` costs half as much and `claude-haiku-5-5` far less. |
| `MULTIVERSE_DEMO` | `1` forces demo mode, `0` forces real AI. |
| `MULTIVERSE_DATA` | Where rehearsals are saved. Default `data/`. |
| `PORT` | Default `8000`. |

**Cost.** Every rehearsal has a spending limit, $5 unless you change it. A full rehearsal on the default
model should cost roughly $2 to $4. That is an estimate from token counts, not a measured figure. The limit
relies on the price table in `multiverse/llm.py`, so update it if prices change. In rare cases a safety
filter makes Claude retry a message on another model, which can add a few cents past the limit.

**Privacy.** Rehearsals are saved only on your computer, but in AI mode what you type is sent to Anthropic to
get answers. The default model requires Anthropic to keep requests for 30 days. Leave out names you wouldn't share.

**On a phone.** `uv run python phone/build.py demo.html` packs the app into one file that runs in any recent phone
browser with nothing installed. On its own it is the pre-written demo. If you publish the file as a Claude artifact
that declares the `sample` capability, Claude plays the talks, writes the playbook and gives feedback, with no API key.
That uses the Claude plan of whoever has the page open. To keep it to about 11 messages for 12 talks (27 for 36), many
talks share one message and each talk is shorter than in the full app. This mode has only been tested with stand-in answers.

The page saves rehearsals in the browser, and some browsers forget those when they close. If the artifact also declares the
`db` and `user` capabilities, rehearsals are kept in a part of the artifact's database that only the signed-in person can read,
and show up on their other devices. If you change the same rehearsal on two devices at once, the last one to save wins.

**Voice.** You can have any talk, the playbook, or just the replies in your own practice, read aloud. This uses the browser's own voice if it
has one. On a phone, the microphone key on the keyboard lets you speak your lines. A Claude artifact that also declares
the `tts` and `dictation` capabilities uses Claude's voices and gets a Speak button, in the browsers and apps that offer them.
This has only been tested with stand-ins, not a real voice or microphone.

**Hands-free.** The phone page can hold a practice talk like a phone call: tap once, speak, pause, hear the answer. A small
speech model ([Moonshine](https://github.com/moonshine-ai/moonshine-js) Tiny) runs in the browser, so the sound stays on the
device. The words still go to Claude, if Claude is playing. To add it, fetch the model (about 52 MB) and build the page beside it:

    uv run python phone/ears/get.py phone-page/ears
    uv run python phone/build.py phone-page/index.html

It needs `https` or `localhost`. As a Claude artifact it also needs the `microphone` capability. It understands English only. In a
small test with computer voices it got about nine words in ten right, and it is weakest on very short phrases. Real use so
far is one short try on a phone.

## How it works

```
cast ─▶ open ─▶ play every talk ─▶ review ─▶ write playbook ─▶ check ─▶ done
                     ▲                │            ▲              │
                     └── split talks ─┘            └─ fix once ───┘
```

1. **Cast.** Three versions of the other person, each with a hidden mood and pressure. For money talks, code
   (not AI) also gives each one a hidden limit.
2. **Open and play.** A coach tries four openings on each person. It never sees what they are hiding, and they
   never see your target or facts until you say them.
3. **Review and split.** A reviewer takes the best and worst talk with each person, finds the message that
   mattered most, and replays from there with two different lines. This happens twice.
4. **Write and check.** One agent writes the playbook from the results. Another looks for made-up facts, bluffs
   and threats, and sends it back once. Anything still doubtful is shown with a warning.

[LangGraph](https://langchain-ai.github.io/langgraph/) runs these steps in parallel and saves progress, so a
rehearsal cut off by a crash carries on after a restart. One you stopped, or that ran into a problem, has a Continue
button. Every message is a row in SQLite that points to the
one before it, which is why any point can be split.

**Scoring.** For money talks: `(deal - today) / (hidden limit - today)`. 100% is the best that person could
ever have given, and no deal is 0%. If the simulated person agrees past their limit, code rejects it. Other
talks are scored by an AI judge, which is less reliable.

## Does rehearsing help?

Measure it. This compares the coach with and without its playbook on new people it never rehearsed with:

```bash
uv run python -m multiverse.scorecard --budget 10 --people 4
```

No result is quoted here because it hasn't been run with real AI yet.

## Limits

- The people are simulated. This is practice, not a prediction of what your boss will say.
- There is no login. It only answers on your own computer, so don't put it on the internet as it is.

## Tests

```bash
uv run pytest
```

No key needed. They cover the real Anthropic library too, with a fake server on the other end.
