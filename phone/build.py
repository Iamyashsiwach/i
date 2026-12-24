"""Pack the page and its stand-in server into one HTML file that opens on any phone.

    uv run python phone/build.py demo.html

With the folder that ears/get.py makes beside that file, the page can also hold a hands-free talk.
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
STATIC = HERE.parent / "multiverse" / "static"
ABOUT = (
    "A practice tool for hard conversations such as asking for a raise. You describe the situation, watch simulated "
    "versions of the other person react across up to 36 branching talks, step in with your own words, and get a one-page "
    "playbook. Claude plays the talks and gives feedback, or a pre-written demo runs instead. You can also talk to them hands-free, like a phone call. Styled like an iPhone app, with chat bubbles and rows of dots."
)
# Puts back a half-filled form if the page is updated while it is open.
KEEP_FORM = (HERE / "keep-form.html").read_text()


def build(ears: bool = False) -> str:
    page = (STATIC / "index.html").read_text()

    def swap(old: str, new: str):
        nonlocal page
        assert page.count(old) == 1, f"index.html changed, fix phone/build.py: {old}"
        page = page.replace(old, new)

    css = (STATIC / "style.css").read_text()
    css += ":root[data-theme=light] { color-scheme: light; }\n:root[data-theme=dark] { color-scheme: dark; }\n"
    files = [HERE / "prompts.js", HERE / "local.js", STATIC / "voice.js", *([HERE / "ears" / "page.js"] if ears else []), STATIC / "app.js"]
    scripts = "".join(f"<script>\n{f.read_text()}</script>\n" for f in files)
    page = re.sub(r'<(input|textarea|select) name="(\w+)"', r'<\1 id="f-\2" name="\2"', page)
    page = re.sub(r'<input type="checkbox" name="(\w+)"', r'<input type="checkbox" id="f-\1" name="\1"', page)
    swap("<title>Conversation Multiverse</title>", f'<title>Conversation Multiverse</title>\n<meta name="claude:search" content="{ABOUT}">')
    swap('<link rel="icon" href="/static/icon.svg">\n', "")
    swap('<link rel="stylesheet" href="/static/style.css">', f"<style>\n{css}</style>")
    for script in ("voice", "app"):
        swap(f'<script src="/static/{script}.js" defer></script>\n', "")
    swap("<strong>Demo mode.</strong> These are canned lines, not AI. Set <code>ANTHROPIC_API_KEY</code> and restart for real rehearsals.",
         "<strong>Demo.</strong> These talks are pre-written, not AI, so don't rely on them. "
         '<span id="ai-note" hidden>When you practice, Claude plays the other person, using your Claude plan.</span>')
    swap("With real AI, what you type is sent to Anthropic to get answers. In demo mode, nothing leaves this computer.",
         "When Claude plays, what you type or say goes to Claude as text. So does anything read aloud in Claude's voice. "
         "In a hands-free talk, your voice is turned into text on this device, and the sound stays here. If you see a Speak button, "
         "that one uses Claude's own speech recognition. Nothing is sent anywhere else.")
    swap("</body>", f"{scripts}{KEEP_FORM}</body>")
    return page


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.write_text(build(ears=(out.parent / "ears" / "worker.js").exists()))
