"""Hotkey registration on SN116 via `btcli subnets register` (burned registration).

btcli asks for the coldkey password on the terminal, so it is run in a pseudo-terminal
(pexpect) and the password is typed into that prompt. The password is never written to
disk or logged; in auto mode it is held in this process's memory until auto mode stops.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import pexpect

import chain

BTCLI = os.environ.get("BTCLI", str(Path.home() / ".local/bin/btcli"))
WALLET_PATH = Path(os.environ.get("BT_WALLET_PATH", str(Path.home() / ".bittensor/wallets")))
NETWORK = os.environ.get("BT_NETWORK", "finney")
NETUID = int(os.environ.get("NETUID", "116"))

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r")
_register_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _read_ss58(path: Path) -> str | None:
    try:
        return json.loads(path.read_text())["ss58Address"]
    except Exception:
        return None


def list_wallets() -> list[dict]:
    """Public addresses only: reads coldkeypub.txt and hotkeys/*pub.txt, never private key files."""
    wallets = []
    if not WALLET_PATH.is_dir():
        return wallets
    for wdir in sorted(p for p in WALLET_PATH.iterdir() if p.is_dir()):
        hotkeys = []
        hdir = wdir / "hotkeys"
        if hdir.is_dir():
            for pub in sorted(hdir.glob("*pub.txt")):
                name = pub.name[: -len("pub.txt")]
                if (hdir / name).exists() and (ss58 := _read_ss58(pub)):
                    hotkeys.append({"name": name, "ss58": ss58})
        wallets.append(
            {"name": wdir.name, "coldkey": _read_ss58(wdir / "coldkeypub.txt"), "hotkeys": hotkeys}
        )
    return wallets


def hotkey_address(wallet: str, hotkey: str) -> str | None:
    return _read_ss58(WALLET_PATH / wallet / "hotkeys" / f"{hotkey}pub.txt")


def _parse_result(output: str) -> dict:
    """btcli --json-output prints a final {"success", "msg", ...} object."""
    for match in reversed(list(re.finditer(r"\{[^{}]*\"success\"[^{}]*\}", output, re.S))):
        try:
            return json.loads(match.group(0).replace("\n", " "))
        except json.JSONDecodeError:
            continue
    lines = [ln.strip(" │╭╮╰╯─") for ln in output.splitlines()]
    tail = " ".join(ln for ln in lines if ln.strip())[-400:]
    return {"success": False, "msg": f"No result from btcli. Last output: {tail or '(none)'}"}


def run_register(wallet: str, hotkey: str, password: str, log) -> dict:
    """Run one burned registration. Returns {"success": bool, "msg": str}."""
    cmd = [
        "subnets", "register",
        "--netuid", str(NETUID),
        "--wallet-name", wallet,
        "--wallet-path", str(WALLET_PATH),
        "--hotkey", hotkey,
        "--network", NETWORK,
        "--no-prompt",
        "--json-output",
    ]
    with _register_lock:
        log(f"btcli subnets register --netuid {NETUID} --wallet-name {wallet} --hotkey {hotkey}")
        child = pexpect.spawn(
            BTCLI, cmd, encoding="utf-8", timeout=240, dimensions=(50, 200),
            env={**os.environ, "COLUMNS": "200"},
        )
        transcript = []
        result = None
        password_sent = False
        try:
            while result is None:
                i = child.expect([r"Enter your password:", r"\[y/n\]", pexpect.EOF, pexpect.TIMEOUT])
                transcript.append(child.before or "")
                if i == 0 and not password_sent:
                    child.sendline(password)
                    password_sent = True
                elif i == 0:  # btcli asks again only when the password was wrong
                    result = {"success": False, "msg": "Wrong coldkey password."}
                elif i == 1:  # never auto-answer a confirmation we did not expect
                    result = {"success": False, "msg": "btcli asked an unexpected y/n question; aborted."}
                elif i == 3:
                    result = {"success": False, "msg": "btcli timed out after 240 s"}
                else:
                    break
        finally:
            if child.isalive():
                child.terminate(force=True)
            child.close()
        output = _ANSI.sub("", "".join(transcript))
        if result is None:
            result = _parse_result(output)
        result["msg"] = str(result.get("msg", "")).replace("\u200e", "")
        log(("OK: " if result.get("success") else "FAILED: ") + str(result.get("msg")))
        return result


class Log:
    def __init__(self, size: int = 300):
        self.lines: deque[str] = deque(maxlen=size)

    def __call__(self, msg: str):
        self.lines.append(f"[{now()}] {msg}")


manual_log = Log()


class AutoRegistrar:
    """Polls the burn cost and registers queued hotkeys when it is at or below max_burn."""

    def __init__(self):
        self.log = Log()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._password: str | None = None
        self.config: dict = {}
        self.queue: list[str] = []
        self.done: list[dict] = []
        self.last_burn: float | None = None
        self.last_check: str | None = None
        self.status = "idle"

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self, wallet: str, hotkeys: list[str], password: str, max_burn_tao: float,
              interval_s: int, max_registrations: int):
        if self.running:
            raise RuntimeError("Auto registration is already running.")
        self._password = password
        self.config = {
            "wallet": wallet, "hotkeys": hotkeys, "max_burn_tao": max_burn_tao,
            "interval_s": interval_s, "max_registrations": max_registrations,
            "started": now(),
        }
        self.queue = list(hotkeys)
        self.done = []
        self._stop.clear()
        self.status = "watching"
        self.log(f"Started: {len(hotkeys)} hotkey(s) from '{wallet}', max burn {max_burn_tao} τ, "
                 f"every {interval_s}s, up to {max_registrations} registration(s)")
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self, reason: str = "Stopped by user"):
        if self.running:
            self._stop.set()
            self.log(reason)
        self._password = None
        self.status = "stopped"

    def _finish(self, reason: str):
        self.log(reason)
        self._password = None
        self.status = "finished"

    def _loop(self):
        wallet = self.config["wallet"]
        while not self._stop.is_set():
            try:
                if len(self.done) >= self.config["max_registrations"]:
                    return self._finish("Reached the registration limit. Auto mode finished.")
                # drop hotkeys that are already registered
                addrs = {hk: hotkey_address(wallet, hk) for hk in self.queue}
                uids = chain.hotkey_uids(NETUID, [a for a in addrs.values() if a])
                for hk, addr in addrs.items():
                    if addr and uids.get(addr) is not None:
                        self.log(f"{hk} already registered (UID {uids[addr]}), skipping")
                        self.queue.remove(hk)
                if not self.queue:
                    return self._finish("All queued hotkeys are registered. Auto mode finished.")

                state = chain.subnet_state(NETUID)
                self.last_burn = state["burn_tao"]
                self.last_check = now()
                if not state["registration_allowed"]:
                    self.status = "waiting: registration closed"
                elif state["burn_tao"] > self.config["max_burn_tao"]:
                    self.status = f"waiting: burn {state['burn_tao']:.6f} τ > max"
                else:
                    hk = self.queue[0]
                    self.status = f"registering {hk}"
                    self.log(f"Burn {state['burn_tao']:.6f} τ ≤ max, registering {hk}")
                    result = run_register(wallet, hk, self._password or "", self.log)
                    if result.get("success"):
                        self.queue.pop(0)
                        self.done.append({"hotkey": hk, "time": now(), "burn_tao": state["burn_tao"]})
                    elif "password" in str(result.get("msg", "")).lower():
                        return self._finish("Wrong password. Auto mode stopped.")
                    elif "insufficient balance" in str(result.get("msg", "")).lower():
                        return self._finish("Coldkey balance too low. Auto mode stopped.")
                    self.status = "watching"
            except Exception as exc:  # network hiccups: keep watching
                self.log(f"Error: {exc}")
            self._stop.wait(self.config["interval_s"])

    def snapshot(self) -> dict:
        return {
            "running": self.running,
            "status": self.status if self.running or self.status != "watching" else "idle",
            "config": self.config,
            "queue": self.queue,
            "done": self.done,
            "last_burn_tao": self.last_burn,
            "last_check": self.last_check,
            "log": list(self.log.lines),
        }


auto = AutoRegistrar()
