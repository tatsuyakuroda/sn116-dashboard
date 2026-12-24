"""The SN116 challenges this dashboard manages.

Every page that works on one challenge (Submission, the ladder, the door and king alerts) takes a challenge id.
"Managed" challenges are the ones you mine: the alert watcher checks their door, king and your rank every round,
and they are the ones offered in the sidebar switcher. Any challenge with a finney door in Carbon's
published_endpoints.json can be managed; the list is kept in data/challenges.json and edited on the Challenges page.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

CARBON_ROOT = Path(os.environ.get("CARBON_ROOT", "/root/sn116/Carbon"))
NETWORK = "finney"
BOARD_BASE = "https://dashboard.carbonphysics.ai"
SETTINGS_FILE = Path(__file__).parent / "data" / "challenges.json"
DEFAULT_MANAGED = ["f08-ribbed-bracket", "cycloidal-gear-tooth-elastohydrodynamic-contact"]

# Short names for tiles, column heads and Telegram titles. Anything not listed uses Carbon's own name.
SHORT = {
    "f08-ribbed-bracket": "Ribbed Bracket",
    "cycloidal-gear-tooth-elastohydrodynamic-contact": "Cycloidal",
}


class UnknownChallenge(ValueError):
    pass


def ver(v) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in str(v).split("."))


def _fetch(url: str, timeout: int = 15):
    req = urllib.request.Request(url, headers={"User-Agent": "sn116-miner-dashboard"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------- doors (Carbon's published endpoints, a local file) ----------

def doors(challenge: str | None = None) -> list[dict]:
    """Published finney doors, newest version first; all challenges when `challenge` is None."""
    path = CARBON_ROOT / "scripts/dev/miner_launchpad/published_endpoints.json"
    rows = [r for r in json.loads(path.read_text())["endpoints"] if r.get("network") == NETWORK]
    if challenge:
        rows = [r for r in rows if r.get("challenge") == challenge]
    return sorted(rows, key=lambda r: ver(r["version"]), reverse=True)


def with_door() -> dict[str, dict]:
    """challenge id -> its newest published door."""
    out: dict[str, dict] = {}
    for r in doors():
        out.setdefault(r["challenge"], r)
    return out


# ---------- names (Carbon's public feed, cached) ----------

_names = {"at": 0.0, "value": {}}


def feed_names() -> dict:
    if time.time() - _names["at"] > 600:
        try:
            _names["value"] = _fetch(f"{BOARD_BASE}/data/names.json").get("names", {})
            _names["at"] = time.time()
        except Exception:
            _names["at"] = time.time() - 540  # keep what we have, try again in a minute
    return _names["value"]


def full_name(cid: str) -> str:
    return (feed_names().get(cid) or {}).get("name") or SHORT.get(cid) or cid


def name(cid: str) -> str:
    """The short name used in titles and alerts."""
    return SHORT.get(cid) or full_name(cid)


# ---------- the managed list ----------

def _settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text())
    except Exception:
        return {}


def managed() -> list[str]:
    ids = _settings().get("managed")
    if not isinstance(ids, list):
        ids = DEFAULT_MANAGED
    try:
        known = with_door()
    except Exception:
        return ids
    return [c for c in ids if c in known]


def set_managed(ids: list[str]) -> list[str]:
    known = with_door()
    bad = [c for c in ids if c not in known]
    if bad:
        raise UnknownChallenge(f"No finney door is published for: {', '.join(bad)}")
    if not ids:
        raise UnknownChallenge("Keep at least one challenge.")
    seen: list[str] = []
    for c in ids:
        if c not in seen:
            seen.append(c)
    SETTINGS_FILE.parent.mkdir(exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({**_settings(), "managed": seen}, indent=1))
    tmp.replace(SETTINGS_FILE)
    return seen


def prepared_roots() -> list[Path]:
    """Folders scanned for exported envelopes: PREPARED_ROOTS, plus "prepared_roots" in data/challenges.json."""
    env = os.environ.get("PREPARED_ROOTS", "/root/sn116/rb22_practice:/root/sn116/cycloidal")
    roots = [p for p in env.split(":") if p] + [str(p) for p in _settings().get("prepared_roots") or []]
    out: list[Path] = []
    for p in roots:
        if Path(p) not in out:
            out.append(Path(p))
    return out


def resolve(cid: str | None) -> str:
    """The challenge a request is about: the one named, else the first managed one."""
    if not cid:
        ids = managed()
        if not ids:
            raise UnknownChallenge("No managed challenge. Pick one on the Challenges page.")
        return ids[0]
    if cid not in with_door():
        raise UnknownChallenge(f"No finney door is published for challenge '{cid}'.")
    return cid
