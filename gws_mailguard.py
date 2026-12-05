"""gws-mailguard: send plain-text Gmail bodies from the gws CLI as HTML.

A plain-text-only Gmail draft opens in the Gmail web composer in "Plain text
mode", and Gmail hard-wraps the body at about 72 characters when that draft is
sent or scheduled from the web UI. The recipient then sees choppy, uneven
lines. Sending the body as simple HTML avoids that, and rejoining paragraphs
that were already hard-wrapped fixes text that arrives pre-wrapped.

Python 3.9+, standard library only.
"""

import os
import re
import sys
from typing import Dict, List, Mapping, Optional

MAIL_WRITE_HELPERS = ("+send", "+reply", "+reply-all", "+forward")

# A line at least this long that runs straight into another line is treated
# as a hard-wrapped line. Agent and editor wraps land at 70-80 characters;
# intentional short lines (addresses, sign-offs) are well under this.
WRAP_MIN_LEN = 50

_GREETING = re.compile(r"^(hi|hey|hello|dear|good (morning|afternoon|evening))\b.*,$", re.I)
_SIGNOFF = re.compile(r"^(best|thanks|thank you|cheers|regards|best regards|talk soon|sincerely),?$", re.I)
_LIST_ITEM = re.compile(r"^\s*([-*•]|\d+[.)])\s")
_URL = re.compile(r"https?://[^\s<]+")
_TRAILING_PUNCT = ".,;:!?)]'"


def _is_wrapped_pair(prev: str, cur: str) -> bool:
    """True if `cur` looks like the continuation of a hard-wrapped `prev`."""
    p = prev.rstrip()
    if not p or not cur.strip():
        return False
    if len(p) < WRAP_MIN_LEN:
        return False
    if p.endswith(":"):
        return False
    if _GREETING.match(p) or _SIGNOFF.match(p):
        return False
    if _LIST_ITEM.match(cur):
        return False
    return True


def unwrap(text: str) -> str:
    """Rejoin paragraphs that were hard-wrapped mid-sentence.

    Short lines, greetings, sign-offs, lines ending in ":" and list items keep
    their line breaks. Limitation: two long lines with no blank line between
    them are indistinguishable from a wrapped paragraph and are joined.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []  # type: List[str]
    prev_physical = ""
    for line in lines:
        if out and _is_wrapped_pair(prev_physical, line):
            out[-1] = out[-1].rstrip() + " " + line.strip()
        else:
            out.append(line)
        prev_physical = line
    return "\n".join(out)


def _escape(s: str) -> str:
    # Apostrophes stay as-is so the text reads naturally in the HTML source.
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _linkify(escaped: str) -> str:
    def repl(m: "re.Match[str]") -> str:
        url = m.group(0)
        tail = ""
        while url and url[-1] in _TRAILING_PUNCT:
            tail = url[-1] + tail
            url = url[:-1]
        return '<a href="{0}">{0}</a>{1}'.format(url, tail)

    return _URL.sub(repl, escaped)


def to_html(text: str) -> str:
    """Render plain text as Gmail-style HTML: one <div> per paragraph, a
    blank <div><br></div> between paragraphs, <br> for line breaks inside one."""
    norm = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    paragraphs = [p for p in re.split(r"\n[ \t]*\n+", norm) if p.strip()]
    rendered = []
    for para in paragraphs:
        lines = [_linkify(_escape(line.rstrip())) for line in para.split("\n")]
        rendered.append("<div>" + "<br>".join(lines) + "</div>")
    return '<div dir="ltr">' + "<div><br></div>".join(rendered) + "</div>"


def convert_body(text: str) -> str:
    return to_html(unwrap(text))


def _guard_off(env: Mapping[str, str]) -> bool:
    return env.get("GWS_MAILGUARD", "").strip().lower() in ("off", "0", "false", "no")


def rewrite_args(args: List[str], env: Optional[Mapping[str, str]] = None) -> List[str]:
    """Return gws args with a plain --body converted to HTML (adds --html).

    Only `gws gmail +send|+reply|+reply-all|+forward` with a --body and no
    --html are changed. Everything else is returned unchanged (as a copy).
    """
    if env is None:
        env = os.environ
    out = list(args)
    if _guard_off(env):
        return out
    try:
        i = out.index("gmail")
    except ValueError:
        return out
    if i + 1 >= len(out) or out[i + 1] not in MAIL_WRITE_HELPERS:
        return out
    if "--html" in out:
        return out
    changed = False
    j = i + 2
    while j < len(out):
        a = out[j]
        if a == "--body" and j + 1 < len(out):
            out[j + 1] = convert_body(out[j + 1])
            changed = True
            j += 2
            continue
        if a.startswith("--body="):
            out[j] = "--body=" + convert_body(a[len("--body="):])
            changed = True
        j += 1
    if changed:
        out.append("--html")
    return out


RECORD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "real-gws")


def _usable(cand: str, me: str) -> bool:
    return os.path.isfile(cand) and os.access(cand, os.X_OK) and os.path.realpath(cand) != me


def find_real_gws(
    self_path: str,
    path: str,
    env: Mapping[str, str],
    record_file: Optional[str] = None,
) -> Optional[str]:
    """Find the real gws binary, in this order:

    1. GWS_MAILGUARD_REAL
    2. the first `gws` on PATH that is not this shim (symlinks to it skipped)
    3. the path install.sh recorded in `record_file` (for shells whose PATH
       lacks the directory gws lives in, e.g. ~/.local/bin over ssh)
    """
    override = env.get("GWS_MAILGUARD_REAL")
    if override:
        return override
    me = os.path.realpath(self_path)
    for d in path.split(os.pathsep):
        if not d:
            continue
        cand = os.path.join(d, "gws")
        if _usable(cand, me):
            return cand
    if record_file and os.path.isfile(record_file):
        try:
            with open(record_file) as f:
                cand = f.read().strip()
        except OSError:
            cand = ""
        if cand and _usable(cand, me):
            return cand
    return None


def main(self_path: str, argv: List[str], env: Optional[Dict[str, str]] = None) -> int:
    if env is None:
        env = dict(os.environ)
    real = find_real_gws(self_path, env.get("PATH", ""), env, record_file=RECORD_FILE)
    if not real:
        sys.stderr.write(
            "gws-mailguard: could not find the real gws on PATH. "
            "Install it (npm i -g @googleworkspace/cli) or set GWS_MAILGUARD_REAL.\n"
        )
        return 127
    new_args = rewrite_args(argv, env)
    if new_args != argv and env.get("GWS_MAILGUARD_VERBOSE"):
        sys.stderr.write("gws-mailguard: sending the plain-text body as HTML\n")
    os.execv(real, [real] + new_args)
    return 0  # not reached
