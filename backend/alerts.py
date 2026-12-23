"""Telegram alerts for SN116 Ribbed Bracket mining, modelled on the SN67 notifier (harnyx-67/sn67/scripts/lib/telegram.ts).

Set TELEGRAM_BOT_TOKEN (from @BotFather) and TELEGRAM_CHAT_ID in dashboard/.env (git-ignored). Without them alerts
only show on the dashboard. A failed send is logged, never raised: an alert must never stop a check or a submission.

The watcher runs inside the dashboard API, checks the public feed, the door and the chain every `interval_s` seconds
(read-only, it never signs or submits), and keeps what it has seen in data/alerts-state.json, so a restart doesn't
repeat an alert. Every alert is kept in data/alerts.jsonl and listed on the Alerts page.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
DATA = Path(__file__).parent / "data"
STATE_FILE = DATA / "alerts-state.json"
SETTINGS_FILE = DATA / "alerts-settings.json"
EVENTS_FILE = DATA / "alerts.jsonl"
BOARD_BASE = "https://dashboard.carbonphysics.ai"
CHALLENGE = "f08-ribbed-bracket"
DASHBOARD_URL = "http://127.0.0.1:5116"

RULES = {
    "new_version": "New Ribbed Bracket version or door",
    "door": "Ribbed Bracket door opens or closes",
    "king_change": "Ribbed Bracket king changes hands",
    "bar_raised": "King improves its own score (score to beat rises)",
    "my_rank": "My hotkeys appear or move on the board",
    "challenges": "A challenge is added or retired on SN116",
    "shares": "Challenge reward shares move (new weights, a new challenge's first slot)",
    "submission": "Result of a submission from this dashboard",
}
DEFAULT_SETTINGS = {"interval_s": 60, "telegram": {rule: True for rule in RULES}}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def _write_json(path: Path, value) -> None:
    DATA.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=1))
    tmp.replace(path)


def _fetch(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": "sn116-miner-dashboard"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _short(addr: str | None, n: int = 6) -> str:
    return f"{addr[:n]}…{addr[-4:]}" if addr else "?"


# ---------- Telegram ----------

def _env() -> dict:
    """Only the Telegram keys from dashboard/.env, re-read on every send so a change needs no restart."""
    out = {}
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
                out[key.strip()] = value.strip().strip('"').strip("'")
    return out


class Telegram:
    def __init__(self):
        self.last_ok: str | None = None
        self.last_error: str | None = None

    def configured(self) -> bool:
        e = _env()
        return bool(e.get("TELEGRAM_BOT_TOKEN") and e.get("TELEGRAM_CHAT_ID"))

    def send(self, text: str) -> tuple[bool, str | None]:
        e = _env()
        token, chat = e.get("TELEGRAM_BOT_TOKEN"), e.get("TELEGRAM_CHAT_ID")
        if not token or not chat:
            return False, "not configured"
        body = json.dumps({"chat_id": chat, "text": f"SN116 · {text}", "disable_web_page_preview": True}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                r.read()
            self.last_ok, self.last_error = now_iso(), None
            return True, None
        except urllib.error.HTTPError as exc:
            # Telegram's reason, e.g. "Bad Request: chat not found" (never contains the token).
            try:
                why = json.load(exc).get("description")
            except Exception:
                why = None
            err = f"HTTP {exc.code}" + (f" ({why})" if why else "")
        except Exception as exc:
            err = type(exc).__name__ + (f": {exc.reason}" if hasattr(exc, "reason") else "")
        self.last_error = f"{now_iso()} · {err}"
        print(f"[telegram] send failed: {err}", flush=True)
        return False, err


telegram = Telegram()


# ---------- events ----------

_events_lock = threading.Lock()


def notify(rule: str, title: str, text: str, force_telegram: bool = False) -> dict:
    """Record an alert for the dashboard and, if that rule is on, send it to Telegram."""
    settings = load_settings()
    want = force_telegram or settings["telegram"].get(rule, False)
    if not want:
        status = "off"
    elif not telegram.configured():
        status = "not configured"
    else:
        ok, err = telegram.send(f"{title}\n{text}")
        status = "sent" if ok else f"failed: {err}"
    event = {"ts": now_iso(), "rule": rule, "title": title, "text": text, "telegram": status}
    with _events_lock:
        DATA.mkdir(exist_ok=True)
        with EVENTS_FILE.open("a") as f:
            f.write(json.dumps(event) + "\n")
    return event


def events(limit: int = 200) -> list[dict]:
    if not EVENTS_FILE.is_file():
        return []
    rows = []
    for line in EVENTS_FILE.read_text().splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows[::-1]


def load_settings() -> dict:
    s = _read_json(SETTINGS_FILE, {})
    out = {"interval_s": int(s.get("interval_s", DEFAULT_SETTINGS["interval_s"])),
           "telegram": {**DEFAULT_SETTINGS["telegram"], **(s.get("telegram") or {})}}
    out["telegram"] = {k: bool(v) for k, v in out["telegram"].items() if k in RULES}
    return out


def save_settings(s: dict) -> None:
    _write_json(SETTINGS_FILE, s)


# ---------- what the watcher looks at ----------

def snapshot(my_hotkeys: dict[str, str]) -> dict:
    """The public state alerts are computed from. Read-only."""
    import submitter  # local import: submitter imports this module for submission alerts

    index = _fetch(f"{BOARD_BASE}/data/index.json")
    newest: dict[str, str] = {}
    for b in index["boards"]:
        cid, v = b["challenge"]["id"], b["challenge"]["version"]
        if cid not in newest or submitter._ver(v) > submitter._ver(newest[cid]):
            newest[cid] = v
    rb_version = newest.get(CHALLENGE)
    snap = {"challenges": newest, "rb_version": rb_version}
    if rb_version:
        board = _fetch(f"{BOARD_BASE}/data/v2/{CHALLENGE}-{rb_version}--no-class.json")
        launch = board.get("launch") or {}
        king = board.get("king") or {}
        entries = (board.get("eligible_leaderboard") or {}).get("entries", [])
        snap.update({
            "king": king.get("hotkey"),
            "king_total": king.get("value"),
            "king_epoch": launch.get("king_since_epoch"),
            "to_beat": launch.get("to_beat"),
            "margin": launch.get("margin"),
            "runner_up": king.get("runner_up"),
            "my": {e["hotkey"]: {"rank": e.get("rank"), "score": e.get("screening_value"), "name": my_hotkeys[e["hotkey"]]}
                   for e in entries if e.get("hotkey") in my_hotkeys},
        })
    door = submitter.door_status()
    snap["door"] = {"version": door.get("version"), "url": door.get("url"), "open": door.get("open"),
                    "versions": door.get("versions"), "error": door.get("error")}
    return snap


def diff(old: dict, new: dict) -> list[tuple[str, str, str]]:
    """(rule, title, text) for every change worth an alert."""
    out = []
    ov, nv = old.get("rb_version"), new.get("rb_version")
    if nv and ov and nv != ov:
        out.append(("new_version", f"🆕 Ribbed Bracket {nv} is live (was {ov})",
                    "A new version starts a fresh board: the first king only needs a total above 0.05. "
                    "Old kits don't carry over: rebuild, preflight and export for the new version. "
                    f"Retry credits carry over.\n{DASHBOARD_URL}/#/submission"))
    od, nd = old.get("door") or {}, new.get("door") or {}
    if od.get("version") and nd.get("version") and od["version"] != nd["version"]:
        out.append(("new_version", f"🚪 New Ribbed Bracket door: {nd['version']} (was {od['version']})", nd.get("url") or ""))
    if od.get("open") is not None and nd.get("open") is not None and od["open"] != nd["open"]:
        if nd["open"]:
            out.append(("door", f"✅ Ribbed Bracket {nd.get('version')} door is open again", nd.get("url") or ""))
        else:
            out.append(("door", f"⛔ Ribbed Bracket {nd.get('version')} door is closed or unreachable",
                        nd.get("error") or "closed to new submissions"))

    oc, nc = old.get("challenges") or {}, new.get("challenges") or {}
    if oc and nc:
        for cid in sorted(set(nc) - set(oc)):
            out.append(("challenges", f"➕ New challenge on SN116: {cid} {nc[cid]}", f"{BOARD_BASE}"))
        for cid in sorted(set(oc) - set(nc)):
            out.append(("challenges", f"➖ Challenge retired: {cid}", ""))
        for cid in sorted(set(oc) & set(nc)):
            if cid != CHALLENGE and oc[cid] != nc[cid]:
                out.append(("challenges", f"🔁 {cid}: {oc[cid]} → {nc[cid]}", ""))

    same_version = ov == nv
    if same_version and old.get("king") and new.get("king"):
        if old["king"] != new["king"]:
            owners = _owners([old["king"], new["king"]])
            same = owners.get(old["king"]) and owners.get(old["king"]) == owners.get(new["king"])
            out.append(("king_change", f"👑 New Ribbed Bracket king: {new.get('king_total')}",
                        f"{_short(new['king'], 8)} (owner {_short(owners.get(new['king']), 8)}) took the crown from "
                        f"{_short(old['king'], 8)} ({old.get('king_total')})"
                        + (" — same owner, different hotkey." if same else ".")
                        + f"\nScore to beat now: {new.get('to_beat')}"))
        elif old.get("king_total") is not None and new.get("king_total") is not None \
                and new["king_total"] > old["king_total"]:
            out.append(("bar_raised", f"📈 Ribbed Bracket king improved: {old['king_total']} → {new['king_total']}",
                        f"{_short(new['king'], 8)} re-crowned itself (full pay for 24 h again). "
                        f"Score to beat: {old.get('to_beat')} → {new.get('to_beat')}"))

    om, nm = old.get("my") or {}, new.get("my") or {}
    for hk, e in nm.items():
        prev = om.get(hk)
        total = f"{e['score']:.3f}" if e.get("score") is not None else "?"
        if not prev:
            out.append(("my_rank", f"🎯 {e['name']} is on the Ribbed Bracket board: #{e['rank']} ({total})",
                        f"King {new.get('king_total')}, to beat {new.get('to_beat')}.\n{DASHBOARD_URL}/#/leaderboard"))
        elif prev.get("rank") != e.get("rank") or prev.get("score") != e.get("score"):
            out.append(("my_rank", f"↕ {e['name']}: #{prev.get('rank')} → #{e['rank']} ({total})",
                        f"King {new.get('king_total')}, to beat {new.get('to_beat')}."))
    for hk, prev in om.items():
        if same_version and hk not in nm:
            out.append(("my_rank", f"⚠ {prev['name']} dropped off the Ribbed Bracket board", f"Was #{prev.get('rank')}."))
    return out


def _owners(hotkeys: list[str]) -> dict:
    try:
        import chain
        return chain.hotkey_owners(hotkeys)
    except Exception:
        return {}


# ---------- watcher ----------

class Watcher:
    def __init__(self):
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.last_check: str | None = None
        self.last_error: str | None = None
        self.next_check: float | None = None
        self.my_hotkeys = lambda: {}

    def check(self) -> list[dict]:
        with self.lock:
            try:
                new = snapshot(self.my_hotkeys())
            except Exception as exc:
                self.last_error = f"{now_iso()} · {type(exc).__name__}: {exc}"
                return []
            old = _read_json(STATE_FILE, None)
            sent = []
            if old is None:
                # First run: remember the current state without alerting, like SN67's batch watcher.
                sent.append(notify("watcher", "Alert watcher started",
                                   f"Watching Ribbed Bracket {new.get('rb_version')} · king {new.get('king_total')} · "
                                   f"to beat {new.get('to_beat')} · door {'open' if new['door'].get('open') else 'closed'}"))
            else:
                for rule, title, text in diff(old, new):
                    sent.append(notify(rule, title, text))
            new["checked"] = now_iso()
            _write_json(STATE_FILE, new)
            self.last_check, self.last_error = new["checked"], None
            return sent

    def _loop(self):
        while not self.stop_event.is_set():
            self.check()
            interval = max(30, load_settings()["interval_s"])
            self.next_check = time.time() + interval
            self.stop_event.wait(interval)

    def start(self, my_hotkeys):
        self.my_hotkeys = my_hotkeys
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="alert-watcher")
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def status(self) -> dict:
        return {
            "running": bool(self.thread and self.thread.is_alive()),
            "last_check": self.last_check,
            "last_error": self.last_error,
            "next_check_in_s": max(0, round(self.next_check - time.time())) if self.next_check else None,
            "state": _read_json(STATE_FILE, None),
        }


watcher = Watcher()


def submission_alert(meta: dict, ok: bool, summary: dict, message: str | None) -> None:
    """Called by submitter when a paid submission run ends."""
    s = summary or {}
    if ok and s.get("total") is not None:
        title = f"📬 Submission graded: total {s['total']}"
    elif ok:
        title = f"📬 Submission finished: {s.get('state') or s.get('grade_state') or 'done'}"
    else:
        title = "❌ Submission did not get a grade"
    lines = [f"{_short(meta.get('hotkey'), 8)} · {Path(meta.get('folder', '')).name} · v{meta.get('version')}"]
    for key in ("state", "grade_state", "reason", "gates"):
        if s.get(key):
            lines.append(f"{key}: {s[key]}")
    if message and not ok:
        lines.append(message[:300])
    lines.append(f"{DASHBOARD_URL}/#/submission")
    notify("submission", title, "\n".join(lines))
