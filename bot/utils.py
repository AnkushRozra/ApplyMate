from __future__ import annotations

import difflib
import logging
import random
import re
import sys
import time
from pathlib import Path

log = logging.getLogger("jobbot")

WAIT_MARK = "@@WAITING@@"
YES_WORDS ={"yes", "y", "true", "1", "agree", "i agree", "accept"}
NO_WORDS = {"no", "n", "false", "0"}
DECLINE_RE = re.compile(r"decline|prefer not|don.?t wish|do not wish|not to (say|disclose|answer)|rather not", re.I)


def setup_logging(log_dir: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        handlers.append(logging.FileHandler(log_dir / f"run-{stamp}.log", encoding="utf-8"))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )


def human_delay(cfg, scale: float = 1.0) -> None:
    lo, hi = cfg.get("limits.delay_seconds", [3, 8])
    time.sleep(random.uniform(lo, hi) * scale)


def short_pause(lo: float = 0.4, hi: float = 1.2) -> None:
    time.sleep(random.uniform(lo, hi))


def norm(text: str | None) -> str:
    text = (text or "").lower().replace("*", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" :?.\n\t")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def yes_no(value: bool) -> str:
    return "Yes" if value else "No"


def best_option(answer: str | None, options: list[str]) -> str | None:
    """Map a free answer onto one of the field's options."""
    if answer is None or not options:
        return None
    a = norm(str(answer))
    opts = [(o, norm(o)) for o in options]
    usable = [(o, n) for o, n in opts if n and not re.match(r"^(select|choose|--|please select)", n)]
    if not usable:
        return None

    for o, n in usable:
        if n == a:
            return o
    if a in YES_WORDS or a in NO_WORDS:
        want_yes = a in YES_WORDS
        for o, n in usable:
            first = n.split()[0] if n.split() else n
            if want_yes and (first in YES_WORDS or n.startswith("yes")):
                return o
            if not want_yes and (first in NO_WORDS or n.startswith("no")):
                return o
    if a == "decline":
        for o, n in usable:
            if DECLINE_RE.search(n):
                return o
    for o, n in usable:
        if a and (a in n or n in a) and len(n) > 1:
            return o
    # Numbers: "4" vs "3-5 years"
    if re.fullmatch(r"\d+(\.\d+)?", a):
        num = float(a)
        for o, n in usable:
            m = re.search(r"(\d+)\s*(?:-|to)\s*(\d+)", n)
            if m and float(m.group(1)) <= num <= float(m.group(2)):
                return o
            m = re.search(r"(\d+)\s*\+|more than (\d+)|above (\d+)", n)
            if m:
                lim = float(next(g for g in m.groups() if g))
                if num >= lim:
                    return o
    match = difflib.get_close_matches(a, [n for _, n in usable], n=1, cutoff=0.6)
    if match:
        return next(o for o, n in usable if n == match[0])
    return None


def ask_user(cfg, message: str) -> str | None:
    """Block for terminal input when interactive mode is on."""
    if not cfg.interactive:
        return None
    print("\n" + "=" * 70)
    print(message)
    print("=" * 70)
    # The dashboard watches for this line and shows Done / Skip buttons.
    print(WAIT_MARK + " " + message.replace("\n", " "), flush=True)
    try:
        return input("> ").strip()
    except EOFError:
        return None
