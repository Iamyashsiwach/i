"""Pack the page and its stand-in server into one HTML file that opens on any phone.

    uv run python phone/build.py demo.html
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
STATIC = HERE.parent / "multiverse" / "static"
ABOUT = (
    "A practice tool for hard conversations such as asking for a raise. You describe the situation, watch simulated "
    "versions of the other person react across up to 36 branching talks, step in with your own words, and get a one-page "
    "playbook. The automatic talks are a demo with pre-written lines. In your own practice chats Claude plays the other person. Shown as rows of dots in blue."
)
# Puts back a half-filled form if the page is updated while it is open.
KEEP_FORM = (HERE / "keep-form.html").read_text()


def build() -> str:
    page = (STATIC / "index.html").read_text()

    def swap(old: str, new: str):
        nonlocal page
        assert page.count(old) == 1, f"index.html changed, fix phone/build.py: {old}"
        page = page.replace(old, new)

    css = (STATIC / "style.css").read_text()
    css += ":root[data-theme=light] { color-scheme: light; }\n:root[data-theme=dark] { color-scheme: dark; }\n"
    scripts = "".join(f"<script>\n{f.read_text()}</script>\n" for f in (HERE / "local.js", STATIC / "app.js"))
    page = re.sub(r'<(input|textarea|select) name="(\w+)"', r'<\1 id="f-\2" name="\2"', page)
    page = re.sub(r'<input type="checkbox" name="(\w+)"', r'<input type="checkbox" id="f-\1" name="\1"', page)
    swap("<title>Conversation Multiverse</title>", f'<title>Conversation Multiverse</title>\n<meta name="claude:search" content="{ABOUT}">')
    swap('<link rel="icon" href="/static/icon.svg">\n', "")
    swap('<link rel="stylesheet" href="/static/style.css">', f"<style>\n{css}</style>")
    swap('<script src="/static/app.js" defer></script>\n', "")
    swap("<strong>Demo mode.</strong> These are canned lines, not AI. Set <code>ANTHROPIC_API_KEY</code> and restart for real rehearsals.",
         "<strong>Demo.</strong> The automatic talks and the playbook are pre-written, not AI, so don't rely on them. "
         '<span id="ai-note" hidden>When you practice yourself, Claude plays the other person. It sees that chat and who '
         "you both are, and it uses your Claude plan.</span>")
    swap("</body>", f"{scripts}{KEEP_FORM}</body>")
    return page


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(build())
