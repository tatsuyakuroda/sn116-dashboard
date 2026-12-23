"""Submit a prepared Ribbed Bracket envelope to the live SN116 validator door.

A "prepared version" is a folder that already holds an exported envelope:
recipe.json + source-envelope.json (+ submission/), as written by
Carbon/scripts/dev/export_submission_envelope_v3.py.

Submission runs Carbon's own `scripts/submit_v3_mainnet.py --envelope-dir <folder>`.
All signing (request auth and the 0.0125 TAO / 2.25 Gamma fee) is done by the miner's
own `carbon-miner-signer`, started by the miner in their terminal. This dashboard never
sees the hotkey, its password, or the coldkey.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

CARBON_ROOT = Path(os.environ.get("CARBON_ROOT", "/root/sn116/Carbon"))
CARBON_PY = Path(os.environ.get("CARBON_PY", str(CARBON_ROOT / ".venv/bin/python")))
PREPARED_ROOTS = [Path(p) for p in os.environ.get(
    "PREPARED_ROOTS", "/root/sn116/rb22_practice").split(":") if p]
SIGNER_DIR = Path.home() / ".carbon" / "signer"
HISTORY = Path(__file__).parent / "data" / "submissions.jsonl"
CHALLENGE = "f08-ribbed-bracket"
NETWORK = "finney"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _fetch(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "sn116-miner-dashboard"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


# ---------- door ----------

def endpoints() -> list[dict]:
    path = CARBON_ROOT / "scripts/dev/miner_launchpad/published_endpoints.json"
    rows = json.loads(path.read_text())["endpoints"]
    return [r for r in rows if r.get("network") == NETWORK and r.get("challenge") == CHALLENGE]


def _ver(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in str(v).split("."))


def door_status() -> dict:
    rows = sorted(endpoints(), key=lambda r: _ver(r["version"]), reverse=True)
    if not rows:
        raise RuntimeError("No published Ribbed Bracket door in Carbon's endpoints file.")
    live = rows[0]
    url = live["intake_url"]
    out = {"version": live["version"], "url": url, "receiver": live["receiver_hotkey"],
           "versions": [r["version"] for r in rows], "open": None, "fee_tao": None, "koth": None}
    try:
        intake = _fetch(f"{url}/carbon/v1/construction/intake")
        out["open"] = not intake.get("closed_to_new_submissions")
        fee = intake.get("fee") or {}
        if fee.get("amount_rao") is not None:
            out["fee_tao"] = fee["amount_rao"] / 1e9
        if fee.get("amount_gamma_units") is not None:
            out["fee_gamma"] = fee["amount_gamma_units"] / 1e9
    except Exception as exc:
        out["open"] = False
        out["error"] = f"Door unreachable: {exc}"
    try:
        out["koth"] = _fetch(f"{url}/carbon/v1/koth/{CHALLENGE}/v3")
    except Exception:
        pass
    return out


# ---------- prepared versions ----------

def _training_of_recipe(recipe: dict) -> dict:
    cfg = ((recipe.get("procedure") or {}).get("configuration") or {})
    return {k: v for k, v in cfg.items() if k != "trainer"}


def list_prepared(live_version: str | None) -> list[dict]:
    found = []
    for root in PREPARED_ROOTS:
        if not root.is_dir():
            continue
        for recipe_path in sorted(root.rglob("recipe.json")):
            folder = recipe_path.parent
            if any(part in {"node_modules", ".venv", ".git"} for part in folder.parts):
                continue
            envelope = folder / "source-envelope.json"
            try:
                recipe = json.loads(recipe_path.read_text())
            except Exception:
                continue
            challenge = recipe.get("challenge") or {}
            if challenge.get("id") != CHALLENGE:
                continue
            item = {
                "path": str(folder),
                "name": str(folder.relative_to(root.parent)) if root.parent in folder.parents else folder.name,
                "version": challenge.get("version"),
                "submission_digest": (recipe.get("source") or {}).get("submission_digest"),
                "training": _training_of_recipe(recipe),
                "exported": datetime.fromtimestamp(recipe_path.stat().st_mtime, timezone.utc)
                .strftime("%Y-%m-%d %H:%M UTC"),
                "warnings": [],
                "ready": True,
            }
            if not envelope.is_file():
                item["warnings"].append("source-envelope.json is missing: export the envelope first.")
                item["ready"] = False
            if live_version and item["version"] != live_version:
                item["warnings"].append(
                    f"Built for v{item['version']}, but the live door is v{live_version}.")
                item["ready"] = False
            # Is the exported envelope older than, or different from, the editable recipe?
            v3 = folder / "recipe_v3.json"
            if v3.is_file():
                try:
                    training = json.loads(v3.read_text()).get("training") or {}
                    diff = sorted(k for k, v in training.items() if item["training"].get(k) != v)
                    if diff:
                        item["warnings"].append(
                            "Exported envelope differs from recipe_v3.json in: " + ", ".join(diff)
                            + ". Re-export to submit what recipe_v3.json says.")
                except Exception:
                    pass
            src = folder / "recipe_v3.py"
            if src.is_file() and src.stat().st_mtime > recipe_path.stat().st_mtime + 1:
                item["warnings"].append("recipe_v3.py was edited after the envelope was exported.")
            found.append(item)
    return found


def export_command(path: str, version: str) -> str:
    return (f"cd {CARBON_ROOT} && PYTHONDONTWRITEBYTECODE=1 {CARBON_PY} -B "
            f"scripts/dev/export_submission_envelope_v3.py --challenge {CHALLENGE} --version {version} "
            f"--kit {path} --out-dir {path} --write-submission-dir")


# ---------- signers ----------

def signer_identity(sock_path: Path) -> str | None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(str(sock_path))
            s.sendall(json.dumps({"protocol": "carbon.miner-signer.v1", "op": "identity"}).encode() + b"\n")
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
        reply = json.loads(data.decode())
        return reply.get("hotkey") if reply.get("ok") else None
    except Exception:
        return None


def running_signers() -> dict[str, str]:
    """hotkey ss58 -> socket path, for every signer that answers."""
    out = {}
    if SIGNER_DIR.is_dir():
        for sock in SIGNER_DIR.glob("*.sock"):
            if (hk := signer_identity(sock)):
                out[hk] = str(sock)
    return out


def signer_command(wallet: str, hotkey_name: str) -> str:
    return (f"{CARBON_ROOT}/.venv/bin/carbon-miner-signer --wallet {wallet} --hotkey {hotkey_name} "
            f"--enable-fee-burns finney --max-daily-fee-tao 0.05")


# ---------- jobs ----------

_JSON_BLOCK = re.compile(r"^\{\n.*?^\}$", re.S | re.M)


def _last_json(text: str):
    for block in reversed(_JSON_BLOCK.findall(text)):
        try:
            return json.loads(block)
        except json.JSONDecodeError:
            continue
    return None


def _find(obj, keys: set, depth=0):
    """First value of any of `keys` found anywhere in a nested dict/list."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] not in (None, "", []):
                return obj[k]
        for v in obj.values():
            if (r := _find(v, keys, depth + 1)) is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            if (r := _find(v, keys, depth + 1)) is not None:
                return r
    return None


def summarise(doc: dict | None) -> dict:
    if not doc:
        return {}
    result = doc.get("result") or {}
    fb = doc.get("exam_feedback") or {}
    return {
        "state": result.get("state"),
        "submission_id": result.get("task_id") or result.get("submission_id"),
        "status": _find(fb, {"status"}),
        "grade_state": _find(fb, {"grade_state", "state"}),
        "total": _find(fb, {"total", "official_total", "score", "screening_value"}),
        "gates": _find(fb, {"gate_names", "failed_gates"}),
        "reason": _find(fb, {"reason", "refusal_detail"}) or _find(result, {"failure", "refusal_code", "code"}),
        "fee": doc.get("fee_preflight"),
        "rail": doc.get("rail_plan"),
    }


class SubmitJob:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.kind = None
        self.log: list[str] = []
        self.result: dict | None = None
        self.proc: subprocess.Popen | None = None
        self.meta: dict = {}

    def _append(self, line: str):
        self.log.append(line.rstrip("\n"))
        if len(self.log) > 2000:
            del self.log[:500]

    def start(self, kind: str, folder: str, version: str, hotkey: str, rail: str, socket_path: str | None):
        with self.lock:
            if self.running:
                raise RuntimeError("A submission job is already running.")
            self.running, self.kind, self.log, self.result = True, kind, [], None
            self.meta = {"kind": kind, "folder": folder, "version": version, "hotkey": hotkey,
                         "rail": rail, "started": now()}
        cmd = [str(CARBON_PY), "-B", "scripts/submit_v3_mainnet.py",
               "--network", NETWORK, "--hotkey", hotkey,
               "--challenge", CHALLENGE, "--version", version,
               "--envelope-dir", folder, "--rail", rail, "--yes"]
        if socket_path:
            cmd += ["--signer-socket", socket_path]
        if kind == "preflight":
            cmd.append("--preflight-only")
        threading.Thread(target=self._run, args=(cmd,), daemon=True).start()

    def _run(self, cmd):
        env = {**os.environ, "CARBON_CHAIN_NETWORK": NETWORK, "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONUNBUFFERED": "1"}
        self._append(f"[{now()}] $ submit_v3_mainnet.py " + " ".join(cmd[3:]))
        if self.kind == "submit":
            self._append("If your signer was started without --max-daily-fee-tao, confirm the fee in the signer's terminal.")
        out_lines = []
        code = None
        try:
            self.proc = subprocess.Popen(cmd, cwd=CARBON_ROOT, env=env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in self.proc.stdout:
                out_lines.append(line)
                self._append(line)
            code = self.proc.wait()
        except Exception as exc:
            self._append(f"Error: {exc}")
        text = "".join(out_lines)
        doc = _last_json(text)
        summary = summarise(doc)
        tail = [ln.strip(" │╭╮╰╯─\n") for ln in out_lines if ln.strip(" │╭╮╰╯─\n")]
        ok = code == 0
        self.result = {"ok": ok, "exit_code": code, "summary": summary, "raw": doc,
                       "message": None if ok else (tail[-1] if tail else "No output")}
        self._append(f"[{now()}] finished with exit code {code}")
        if self.kind == "submit":
            HISTORY.parent.mkdir(exist_ok=True)
            with HISTORY.open("a") as f:
                f.write(json.dumps({**self.meta, "finished": now(), "ok": ok, "exit_code": code,
                                    "summary": summary, "message": self.result["message"],
                                    "recipe_digest": (doc or {}).get("recipe_digest")}) + "\n")
            try:
                import alerts
                alerts.submission_alert(self.meta, ok, summary, self.result["message"])
            except Exception as exc:  # an alert must never break a submission
                self._append(f"Alert not sent: {exc}")
        self.running = False
        self.proc = None

    def cancel(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self._append(f"[{now()}] cancelled by user (anything already sent to the door stays sent)")

    def snapshot(self) -> dict:
        return {"running": self.running, "kind": self.kind, "meta": self.meta,
                "log": self.log[-400:], "result": self.result}


job = SubmitJob()


def history() -> list[dict]:
    if not HISTORY.is_file():
        return []
    rows = []
    for line in HISTORY.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return list(reversed(rows))
