"""Each challenge's share of SN116 rewards, measured every chain epoch from on-chain incentive.

How a share is measured
  Every challenge has a slot in the miner pool. Its king's UID gets that slot x 0.5^(days held) (MINING.md: the
  full slot for 24 h, then half, then a quarter...). The chain only shows each UID's total incentive, so
    slot = incentive(king UID) / 0.5^floor(hours held / 24)
  is exact when the UID holds just that one crown. A UID holding several crowns shows their sum: those
  challenges are reported as a group, not split. Epochs too close to a halving or a crown change are left out.

Schedule check
  The last published table is WEIGHTS_20261219.md (v23). Each epoch the single-crown slots are compared with it
  (fitting one common scale, about 0.78, as on-chain incentive also pays the vaults); multi-crown UIDs are checked
  against the sum the table predicts. When that stops fitting, the weights have changed.

History: the public node keeps about 3 days of state, so on first start up to MAX_BACKFILL epochs are read back.
After that one row is added per epoch to data/shares.jsonl, read-only; nothing here signs anything.
"""

from __future__ import annotations

import json
import statistics
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import chain
import dominance

NETUID = 116
DATA = Path(__file__).parent / "data"
FILE = DATA / "shares.jsonl"
STATE_FILE = DATA / "shares-state.json"
CARBON_EPOCH = 360          # Carbon counts epochs as block // 360
BLOCK_S = 12
MAX_BACKFILL = 72           # epochs, about 3.6 days; the node discards older state
MARGIN_H = 2.5              # hours: validators can lag a crown change by ~1-2 epochs, so stay this far from changes
MOVE_PP = 1.0               # alert when a challenge's slot moves this many percentage points

# Carbon's last published schedule, % of the miner pool (docs/WEIGHTS_20261219.md, v23, live 20 Dec 00:42 UTC).
SCHEDULE = {
    "date": "19 Dec 2026 (v23)",
    "pct": {
        "cross-roller-bearing-tilt-contact": 10.80,
        "rack-cdu-manifold-uqd-maldistribution": 10.69,
        "two-phase-microchannel-boiling-coldplate": 10.64,
        "package-warpage-tim-mechanics": 10.58,
        "qdd-active-notch-thermal-simplex-policy": 10.24,
        "f08-ribbed-bracket": 9.37,
        "cowos-pinfin-jet-coldplate": 8.95,
        "electric-motor-magnetics": 7.13,
        "strainwave-flexspline-mechanics": 6.87,
        "qdd-3d-endwinding-and-ac-slot-eddy": 5.59,
        "ai-coldplate-nextstate-twin": 4.78,
        "coupled-actuator-nextstate-twin": 4.36,
    },
}

_TS_KEY = "0x" + (chain._twox128(b"Timestamp") + chain._twox128(b"Now")).hex()


def _utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_at(block: int) -> dict:
    """Incentive, emission and time at one block. Retries: some public nodes have pruned old state."""
    keys = {"inc": chain._key("Incentive", chain._u16(NETUID)), "em": chain._key("Emission", chain._u16(NETUID)),
            "ts": _TS_KEY}
    last = None
    for attempt in range(6):
        try:
            h = chain.rpc("chain_getBlockHash", [block])
            res = chain.rpc("state_queryStorageAt", [list(keys.values()), h])
            v = {k: val for k, val in res[0]["changes"]} if res else {}
            inc = [x / 65535 for x in chain._vec(v.get(keys["inc"]), 2)]
            em = [x / 1e9 for x in chain._vec(v.get(keys["em"]), 8)]
            ts = chain._le_int(v.get(keys["ts"]))
            if not inc or ts is None:
                raise RuntimeError("empty state")
            return {"inc": inc, "em": em, "ms": ts}
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(min(30, 2 ** attempt) if "429" in str(exc) else 0.5)  # 429: the public node rate-limits
    raise RuntimeError(f"block {block}: {last}")


class _Net:
    """UID <-> hotkey <-> coldkey on SN116, refreshed hourly."""

    def __init__(self):
        self.at = 0.0
        self.uid_of: dict[str, int] = {}
        self.owner_of_uid: dict[int, str] = {}

    def refresh(self, force: bool = False):
        if not force and time.time() - self.at < 3600 and self.uid_of:
            return
        n = chain.subnet_state(NETUID)["neurons"] or 0
        uid_hk = chain.subnet_hotkeys(NETUID, n)
        owners = chain.hotkey_owners(list(uid_hk.values()))
        self.uid_of = {hk: uid for uid, hk in uid_hk.items()}
        self.owner_of_uid = {uid: owners.get(hk) for uid, hk in uid_hk.items()}
        self.at = time.time()


net = _Net()


def _crowns(boards: list[dict], head_block: int, head_ms: int) -> list[dict]:
    """Every known crown per challenge with the block range it started in (newest first)."""
    out = []
    for b in boards:
        rows = []
        crowned = dominance._parse_utc(b.get("crowned_utc"))
        for i, c in enumerate(b["changes"]):
            ep = c.get("since_epoch")
            if ep is None:
                continue
            lo, hi = ep * CARBON_EPOCH, ep * CARBON_EPOCH + CARBON_EPOCH - 1
            if i == 0 and crowned and c.get("hotkey") == b.get("king"):
                exact = head_block - round((head_ms - crowned.timestamp() * 1000) / 1000 / BLOCK_S)
                lo = hi = exact
            rows.append({"hotkey": c.get("hotkey"), "from": c.get("from_hotkey"), "lo": lo, "hi": hi})
        if not rows and b.get("king") and b.get("king_since_epoch") is not None:
            ep = b["king_since_epoch"]
            rows.append({"hotkey": b["king"], "lo": ep * CARBON_EPOCH, "hi": ep * CARBON_EPOCH + CARBON_EPOCH - 1})
        out.append({"challenge": b["challenge"], "version": b["version"], "rows": rows})
    return out


def _kings_at(crowns: list[dict], step: int) -> dict:
    """Who held each crown at a step block, how long, and whether that is certain."""
    margin = MARGIN_H * 3600 / BLOCK_S
    kings = {}
    for c in crowns:
        k = None
        rows_ = c["rows"]
        for i, r in enumerate(rows_):  # newest first
            if r["lo"] > step:
                continue  # started after this epoch
            if r["hi"] > step - margin:  # may have started just before or after the step, or weights lag
                k = {"hotkey": r["hotkey"], "uncertain": "crown change"}
                if i + 1 < len(rows_) and rows_[i + 1]["hotkey"] != r["hotkey"]:
                    k["alt_uid"] = net.uid_of.get(rows_[i + 1]["hotkey"])
                break
            h_lo = (step - r["hi"]) * BLOCK_S / 3600
            h_hi = (step - r["lo"]) * BLOCK_S / 3600
            f_lo, f_hi = int((h_lo - MARGIN_H) // 24), int((h_hi + MARGIN_H) // 24)
            k = {"hotkey": r["hotkey"], "hours": round((h_lo + h_hi) / 2, 2),
                 "factor": 0.5 ** max(0, int(((h_lo + h_hi) / 2) // 24))}
            if f_lo != f_hi:
                k["uncertain"] = "near a halving"
            break
        if k is None and rows_ and rows_[-1].get("from"):
            # before the oldest change we know: the holder it took the crown from, since an unknown time
            k = {"hotkey": rows_[-1]["from"], "uncertain": "crown age not known"}
        if k:
            k["uid"] = net.uid_of.get(k["hotkey"])
            kings[c["challenge"]] = k
        else:
            kings[c["challenge"]] = {"uncertain": "king not known"}
    return kings


def _record(step: int, crowns: list[dict]) -> dict:
    s = _state_at(step)
    inc, em = s["inc"], s["em"]
    top = max(range(len(inc)), key=lambda i: inc[i])
    alpha_full = em[top] / inc[top] if inc[top] and top < len(em) else None
    vaults = {uid for uid, ck in net.owner_of_uid.items() if ck in dominance.VAULTS}
    return {
        "step_block": step,
        "utc": _utc(s["ms"]),
        "carbon_epoch": step // CARBON_EPOCH,
        "alpha_full": round(alpha_full, 4) if alpha_full else None,  # alpha per epoch for 100% of incentive
        "vault_share": round(sum(inc[u] for u in vaults if u < len(inc)), 6),
        "incentive": {str(i): round(x, 6) for i, x in enumerate(inc) if x > 0},
        "kings": _kings_at(crowns, step),
    }


# ---------- analysis ----------

def analyse(row: dict) -> dict:
    """Clean per-challenge slots, multi-crown groups and the schedule check for one epoch."""
    inc = row["incentive"]
    groups: dict[int, list[str]] = {}
    tainted = set()  # UIDs that may also be paid for a crown whose holder at this epoch is uncertain
    for cid, k in row["kings"].items():
        if k.get("uid") is not None:
            groups.setdefault(k["uid"], []).append(cid)
        if k.get("alt_uid") is not None:
            tainted.add(k["alt_uid"])
    slots, items = {}, {}
    for cid, k in row["kings"].items():
        uid = k.get("uid")
        share = inc.get(str(uid), 0.0) if uid is not None else None
        it = {"uid": uid, "hotkey": k.get("hotkey"), "share": share, "factor": k.get("factor"),
              "hours": k.get("hours"), "uncertain": k.get("uncertain"),
              "shared_with": [c for c in groups.get(uid, []) if c != cid] if uid is not None else []}
        if uid is not None and not it["shared_with"] and uid not in tainted and not k.get("uncertain") \
                and k.get("factor") and share:
            it["slot"] = share / k["factor"]
            slots[cid] = it["slot"]
        items[cid] = it

    plan = SCHEDULE["pct"]
    ratios = {c: slots[c] * 100 / plan[c] for c in slots if c in plan}
    check = {"status": "unknown", "ratios": len(ratios)}
    if len(ratios) >= 2:
        scale = statistics.median(ratios.values())
        spread = max(abs(r / scale - 1) for r in ratios.values())
        resid = {}
        for uid, cids in groups.items():
            ks = [row["kings"][c] for c in cids]
            if len(cids) < 2 or uid in tainted or any(c not in plan for c in cids) or any(k.get("uncertain") or not k.get("factor") for k in ks):
                continue
            pred = scale * sum(plan[c] * row["kings"][c]["factor"] for c in cids) / 100
            resid[str(uid)] = round((inc.get(str(uid), 0.0) - pred) * 100, 3)
        worst = max([abs(v) for v in resid.values()], default=0.0)
        ok = spread <= 0.03 and worst <= 0.5
        check = {"status": "on_schedule" if ok else "changed", "scale": round(scale, 4),
                 "spread_pct": round(spread * 100, 2), "group_resid_pp": resid, "ratios": len(ratios)}
    return {"items": items, "slots": slots, "groups": {str(u): c for u, c in groups.items() if len(c) > 1},
            "check": check}


# ---------- storage + recorder ----------

def rows() -> list[dict]:
    if not FILE.is_file():
        return []
    out = []
    for line in FILE.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except Exception:  # noqa: BLE001
            pass
    out.sort(key=lambda r: r["step_block"])
    return out


def _append(new: list[dict]):
    DATA.mkdir(exist_ok=True)
    with FILE.open("a") as f:
        for r in new:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")


def _fetch_json(url: str):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "sn116-miner-dashboard"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.thread = None
        self.last_error = None
        self.backfilling = False
        self.checked_at = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_ev.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="shares-recorder")
        self.thread.start()

    def stop(self):
        self.stop_ev.set()

    def status(self) -> dict:
        return {"running": bool(self.thread and self.thread.is_alive()), "backfilling": self.backfilling,
                "last_error": self.last_error, "checked_at": self.checked_at}

    def _loop(self):
        while not self.stop_ev.is_set():
            try:
                self.tick()
                self.last_error = None
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)[:300]
            self.stop_ev.wait(60)

    def tick(self):
        with self.lock:
            e = chain.epoch_status(NETUID)
            last, tempo = e["last_step_block"], e["tempo"]
            have = {r["step_block"] for r in rows()}
            if last in have:
                self.checked_at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
                return
            net.refresh()
            boards, _ = dominance.load_boards(_fetch_json)
            crowns = _crowns(boards, e["block"], e["block_time_ms"])
            first_run = not have
            todo = [last - i * tempo for i in range(MAX_BACKFILL if first_run else 1, 0, -1)] + [last]
            todo = sorted({s for s in todo if s not in have})
            self.backfilling = first_run
            new = []
            for s in todo:
                if len(todo) > 1:
                    time.sleep(0.6)  # stay under the public node's rate limit
                try:
                    new.append(_record(s, crowns))
                except Exception as exc:  # noqa: BLE001
                    if s == last:
                        raise
                    self.last_error = f"skipped old epoch: {exc}"[:300]
            _append(new)
            self.backfilling = False
            self.checked_at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
            if not first_run and new:
                self._alerts(new[-1])
            elif first_run and new:
                _write_json(STATE_FILE, _seen(new))

    def _alerts(self, row: dict):
        import alerts
        names = _names()
        a = analyse(row)
        state = _read_json(STATE_FILE, {})
        prev_slots = state.get("slots", {})
        msgs = []
        if state.get("status") == "on_schedule" and a["check"]["status"] == "changed":
            msgs.append("Shares no longer match the 19 Dec schedule: the new weights look live.")
        moves = []
        for cid, slot in a["slots"].items():
            old = prev_slots.get(cid)
            if old is None:
                if cid not in state.get("known", []):  # a challenge that opened after recording began
                    moves.append(f"{names.get(cid, cid)}: first measured slot {slot * 100:.2f}% of SN116 incentive")
            elif abs(slot - old) * 100 >= MOVE_PP:
                moves.append(f"{names.get(cid, cid)}: {old * 100:.2f}% → {slot * 100:.2f}%")
        if moves:
            msgs.append("\n".join(moves))
        new_state = _seen([row], state)
        _write_json(STATE_FILE, new_state)
        if msgs:
            alerts.notify("shares", "⚖ SN116 challenge shares moved",
                          "\n".join(msgs) + f"\nEpoch at block {row['step_block']:,} ({row['utc']}).")


def _seen(new_rows: list[dict], state: dict | None = None) -> dict:
    state = dict(state or {})
    slots = dict(state.get("slots", {}))
    status = state.get("status")
    known = set(state.get("known", []))
    for r in new_rows:
        known.update(r["kings"].keys())
        a = analyse(r)
        slots.update(a["slots"])
        if a["check"]["status"] != "unknown":
            status = a["check"]["status"]
    return {"slots": slots, "status": status, "known": sorted(known)}


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except Exception:  # noqa: BLE001
        return default


def _write_json(path: Path, value):
    DATA.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=1))
    tmp.replace(path)


_names_cache: dict = {"at": 0, "v": {}}


def _names() -> dict:
    if time.time() - _names_cache["at"] > 3600:
        try:
            raw = _fetch_json(f"{dominance.BOARD_BASE}/data/names.json").get("names", {})
            _names_cache.update(at=time.time(), v={k: (v or {}).get("name") or k for k, v in raw.items()})
        except Exception:  # noqa: BLE001
            pass
    return _names_cache["v"]


recorder = Recorder()


# ---------- API view ----------

def view(alpha_price_tao: float | None, boards: list[dict]) -> dict:
    live_challenges = [b["challenge"] for b in boards]
    now = datetime.now(timezone.utc)
    pay_now = {}
    for b in boards:
        c = dominance._parse_utc(b.get("crowned_utc"))
        if c and b.get("king"):
            h = (now - c).total_seconds() / 3600
            pay_now[b["challenge"]] = {"hotkey": b["king"], "hours": round(h, 2), "factor": 0.5 ** max(0, int(h // 24))}
    hist = rows()
    names = _names()
    if not hist:
        return {"ready": False, "recorder": recorder.status(), "epochs": []}
    epochs = []
    first_changed = None
    prev_status = None
    for r in hist:
        a = analyse(r)
        st = a["check"]["status"]
        if st == "changed" and prev_status == "on_schedule" and first_changed is None:
            first_changed = {"step_block": r["step_block"], "utc": r["utc"]}
        if st != "unknown":
            prev_status = st
        epochs.append({"step_block": r["step_block"], "utc": r["utc"],
                       "slots": {c: round(v * 100, 3) for c, v in a["slots"].items()},
                       "status": st, "scale": a["check"].get("scale")})
    latest = hist[-1]
    a = analyse(latest)
    scale = next((e["scale"] for e in reversed(epochs) if e["scale"]), None)
    per_day = 86400 / (CARBON_EPOCH * BLOCK_S)

    owners = {}
    hks = [k.get("hotkey") for k in latest["kings"].values() if k.get("hotkey")]
    try:
        hk_owner = chain.hotkey_owners(hks)
        idents = chain.coldkey_identities([c for c in set(hk_owner.values()) if c])
        owners = {hk: {"coldkey": ck, "name": (idents.get(ck) or {}).get("name")} for hk, ck in hk_owner.items()}
    except Exception:  # noqa: BLE001
        pass

    def last_clean(cid):
        for e in reversed(epochs):
            if cid in e["slots"]:
                return e
        return None

    recent = [c for r in hist[-20:] for c in r["kings"]]  # keep a retired challenge listed for about a day
    cids = list(dict.fromkeys([*live_challenges, *latest["kings"].keys(), *recent]))
    challenges = []
    for cid in cids:
        it = a["items"].get(cid, {})
        lc = last_clean(cid)
        slot_pct = lc["slots"][cid] if lc else None
        pn = pay_now.get(cid) or {}
        challenges.append({
            "challenge": cid, "name": names.get(cid, cid), "live": cid in live_challenges,
            "king": it.get("hotkey"), "owner": owners.get(it.get("hotkey")), "uid": it.get("uid"),
            "hours": pn.get("hours", it.get("hours")), "factor": pn.get("factor", it.get("factor")),
            "uncertain": it.get("uncertain"),
            "share_pct": round(it["share"] * 100, 3) if it.get("share") is not None else None,
            "shared_with": it.get("shared_with") or [],
            "slot_pct": slot_pct, "slot_now": cid in a["slots"],
            "slot_utc": lc["utc"] if lc else None,
            "plan_pct": SCHEDULE["pct"].get(cid),
            "plan_onchain_pct": round(SCHEDULE["pct"][cid] * scale, 3) if scale and cid in SCHEDULE["pct"] else None,
        })
        best = slot_pct if slot_pct is not None else challenges[-1]["plan_onchain_pct"]
        challenges[-1].update({
            "alpha_day_full": round(best / 100 * latest["alpha_full"] * per_day, 1)
                              if best is not None and latest.get("alpha_full") else None,
        })
    challenges.sort(key=lambda c: (not c["live"], -(c["slot_pct"] if c["slot_pct"] is not None else (c["plan_onchain_pct"] or -1))))

    groups = []
    for uid, cids_ in a["groups"].items():
        hk = latest["kings"][cids_[0]].get("hotkey")
        groups.append({"uid": int(uid), "challenges": cids_, "owner": owners.get(hk),
                       "share_pct": round(latest["incentive"].get(uid, 0.0) * 100, 3),
                       "resid_pp": a["check"].get("group_resid_pp", {}).get(uid)})
    groups.sort(key=lambda g: -g["share_pct"])

    king_uids = {str(k["uid"]) for k in latest["kings"].values() if k.get("uid") is not None}
    kings_share = sum(v for u, v in latest["incentive"].items() if u in king_uids)
    return {
        "ready": True,
        "recorder": recorder.status(),
        "schedule": SCHEDULE,
        "check": {**a["check"], "first_changed": first_changed, "scale_used": scale},
        "latest": {"step_block": latest["step_block"], "utc": latest["utc"],
                   "alpha_full": latest.get("alpha_full"), "alpha_price_tao": alpha_price_tao,
                   "epochs_per_day": per_day,
                   "kings_pct": round(kings_share * 100, 2),
                   "vault_pct": round(latest.get("vault_share", 0) * 100, 2),
                   "other_pct": round((1 - kings_share - latest.get("vault_share", 0)) * 100, 2)},
        "challenges": challenges,
        "groups": groups,
        "epochs": epochs,
        "names": names,
    }
