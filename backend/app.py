"""SN116 miner dashboard API (several challenges, see challenges.py).  Run: uvicorn app:app --host 127.0.0.1 --port 8116"""

from __future__ import annotations

import json
import threading
import time
import urllib.request

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

import chain
import challenges
import registrar
from registrar import NETUID, auto, manual_log

app = FastAPI(title="SN116 Miner Dashboard")

BOARD_BASE = "https://dashboard.carbonphysics.ai"
_cache: dict = {}


def _challenge(cid: str | None) -> str:
    """The challenge a request is about: `?challenge=<id>`, else the first managed one."""
    try:
        return challenges.resolve(cid)
    except challenges.UnknownChallenge as exc:
        raise HTTPException(404, str(exc))


def cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    value = fn()
    _cache[key] = (time.time(), value)
    return value


def fetch_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "sn116-miner-dashboard"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


# ---------- registration ----------

@app.get("/api/subnet")
def subnet():
    try:
        return cached("subnet", 10, lambda: chain.subnet_state(NETUID))
    except Exception as exc:
        raise HTTPException(502, f"Chain read failed: {exc}")


@app.get("/api/wallets")
def wallets():
    data = registrar.list_wallets()
    addrs = [hk["ss58"] for w in data for hk in w["hotkeys"]]
    try:
        uids = chain.hotkey_uids(NETUID, addrs)
    except Exception:
        uids = {}
    for w in data:
        for hk in w["hotkeys"]:
            hk["uid"] = uids.get(hk["ss58"])
    return {"netuid": NETUID, "network": registrar.NETWORK, "wallets": data}


class ManualReq(BaseModel):
    wallet: str
    hotkey: str
    password: str
    max_burn_tao: float = Field(gt=0)


_manual = {"running": False, "result": None}


@app.post("/api/register/manual")
def register_manual(req: ManualReq):
    if _manual["running"]:
        raise HTTPException(409, "A manual registration is already running.")
    if not registrar.hotkey_address(req.wallet, req.hotkey):
        raise HTTPException(404, "Hotkey not found in that wallet.")
    state = chain.subnet_state(NETUID)
    if state["burn_tao"] > req.max_burn_tao:
        raise HTTPException(
            409, f"Burn is {state['burn_tao']:.6f} τ, above your max of {req.max_burn_tao} τ. Nothing sent."
        )

    def job():
        try:
            _manual["result"] = registrar.run_register(req.wallet, req.hotkey, req.password, manual_log)
        except Exception as exc:
            manual_log(f"Error: {exc}")
            _manual["result"] = {"success": False, "msg": str(exc)}
        finally:
            _manual["running"] = False

    _manual.update(running=True, result=None)
    manual_log(f"Manual registration of {req.wallet}/{req.hotkey} at burn {state['burn_tao']:.6f} τ")
    threading.Thread(target=job, daemon=True).start()
    return {"started": True}


@app.get("/api/register/manual")
def manual_status():
    return {**_manual, "log": list(manual_log.lines)}


class AutoReq(BaseModel):
    wallet: str
    hotkeys: list[str] = Field(min_length=1)
    password: str
    max_burn_tao: float = Field(gt=0)
    interval_s: int = Field(default=30, ge=12, le=3600)
    max_registrations: int = Field(default=1, ge=1, le=256)


@app.post("/api/register/auto/start")
def auto_start(req: AutoReq):
    for hk in req.hotkeys:
        if not registrar.hotkey_address(req.wallet, hk):
            raise HTTPException(404, f"Hotkey {hk} not found in wallet {req.wallet}.")
    try:
        auto.start(req.wallet, req.hotkeys, req.password, req.max_burn_tao,
                   req.interval_s, req.max_registrations)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return auto.snapshot()


@app.post("/api/register/auto/stop")
def auto_stop():
    auto.stop()
    return auto.snapshot()


@app.get("/api/register/auto")
def auto_status():
    return auto.snapshot()


# ---------- leaderboard ----------

def _load_board(cid: str):
    index = cached("index", 30, lambda: fetch_json(f"{BOARD_BASE}/data/index.json"))
    boards = [b for b in index["boards"] if b["challenge"]["id"] == cid]
    if not boards:
        raise RuntimeError(f"Carbon's public feed has no {challenges.name(cid)} board yet.")
    version_key = lambda b: tuple(int(x) for x in b["challenge"]["version"].split("."))
    board_ref = max(boards, key=version_key)
    board = fetch_json(f"{BOARD_BASE}/data/v2/{board_ref['slug']}.json")
    return board_ref, board


def _network_owners():
    """Every UID on SN116 with its hotkey and owning coldkey."""
    n = chain.subnet_state(NETUID)["neurons"] or 0
    uid_hk = chain.subnet_hotkeys(NETUID, n)
    hk_owner = chain.hotkey_owners(list(uid_hk.values()))
    uids_per_owner: dict[str, int] = {}
    for hk in uid_hk.values():
        ck = hk_owner.get(hk)
        if ck:
            uids_per_owner[ck] = uids_per_owner.get(ck, 0) + 1
    return {"uid_of": {hk: uid for uid, hk in uid_hk.items()}, "uids_per_owner": uids_per_owner}


def _board(cid: str):
    return cached(f"board:{cid}", 60, lambda: _load_board(cid))


@app.get("/api/leaderboard")
def leaderboard(challenge: str | None = None):
    cid = _challenge(challenge)
    try:
        board_ref, board = _board(cid)
    except Exception as exc:
        raise HTTPException(502, f"Leaderboard fetch failed: {exc}")

    mine = {hk["ss58"]: f"{w['name']}/{hk['name']}"
            for w in registrar.list_wallets() for hk in w["hotkeys"]}
    ladder = board.get("eligible_leaderboard") or {}
    entries = [
        {
            "rank": e.get("rank"),
            "hotkey": e.get("hotkey"),
            "uid": e.get("uid"),
            "score": e.get("screening_value"),
            "state": e.get("challenger_state"),
            "is_king": e.get("is_king", False),
            "mine": mine.get(e.get("hotkey")),
        }
        for e in ladder.get("entries", [])
    ]
    # The public feed omits UIDs and owners; investigate them on chain (batched reads, cached).
    owners: list[dict] = []
    owner_error = None
    try:
        ranked = [e["hotkey"] for e in entries if e["hotkey"]]
        net = cached("network_owners", 300, _network_owners)
        hk_owner = cached(f"owners:{hash(tuple(ranked))}", 300, lambda: chain.hotkey_owners(ranked))
        identities = cached(
            f"ident:{hash(tuple(sorted(set(filter(None, hk_owner.values())))))}", 600,
            lambda: chain.coldkey_identities([c for c in hk_owner.values() if c]),
        )
        my_coldkeys = {w["coldkey"]: w["name"] for w in registrar.list_wallets() if w["coldkey"]}
        for e in entries:
            if e["uid"] is None:
                e["uid"] = net["uid_of"].get(e["hotkey"])
            ck = hk_owner.get(e["hotkey"])
            e["coldkey"] = ck
            e["owner_name"] = (identities.get(ck) or {}).get("name")

        by_owner: dict[str, dict] = {}
        for e in entries:
            ck = e["coldkey"] or "unknown"
            o = by_owner.setdefault(ck, {
                "coldkey": e["coldkey"],
                "identity": identities.get(ck),
                "name": (identities.get(ck) or {}).get("name"),
                "mine": my_coldkeys.get(ck),
                "uids_on_subnet": net["uids_per_owner"].get(ck, 0),
                "hotkeys": [],
            })
            o["hotkeys"].append({"hotkey": e["hotkey"], "rank": e["rank"], "uid": e["uid"],
                                 "score": e["score"], "is_king": e["is_king"]})
        for o in by_owner.values():
            o["ranked_hotkeys"] = len(o["hotkeys"])
            o["best_rank"] = min(h["rank"] for h in o["hotkeys"])
            o["best_score"] = max(h["score"] or 0 for h in o["hotkeys"])
            o["holds_king"] = any(h["is_king"] for h in o["hotkeys"])
        owners = sorted(by_owner.values(), key=lambda o: o["best_rank"])
    except Exception as exc:
        owner_error = f"Owner lookup failed: {exc}"
    king = board.get("king") or {}
    return {
        "challenge": board["challenge"]["id"],
        "name": challenges.name(cid),
        "version": board["challenge"]["version"],
        "labels": board.get("labels", []),
        "phase": board.get("phase"),
        "generated_at": board.get("generated_at"),
        "age_seconds": (board.get("freshness") or {}).get("age_seconds"),
        "section": (board.get("ranking_section") or {}).get("label"),
        "king": {"hotkey": king.get("hotkey"), "score": king.get("value"),
                 "margin": king.get("margin"), "runner_up": king.get("runner_up"),
                 "mine": mine.get(king.get("hotkey"))},
        "target_to_beat": (board.get("target_to_beat") or {}).get("value"),
        "entries": entries,
        "owners": owners,
        "owner_error": owner_error,
        "subnet_owner_count": len({c for c in cached("network_owners", 300, _network_owners)["uids_per_owner"]}) if not owner_error else None,
        "source": f"{BOARD_BASE}/data/v2/{board_ref['slug']}.json",
    }


# ---------- submission ----------

import submitter  # noqa: E402


def _door(cid: str) -> dict:
    return cached(f"door:{cid}", 30, lambda: submitter.door_status(cid))


@app.get("/api/submission/door")
def submission_door(challenge: str | None = None):
    cid = _challenge(challenge)
    try:
        return _door(cid)
    except Exception as exc:
        raise HTTPException(502, str(exc))


@app.get("/api/submission/prepared")
def submission_prepared(challenge: str | None = None):
    cid = _challenge(challenge)
    try:
        live = _door(cid)["version"]
    except Exception:
        live = None
    items = submitter.list_prepared(cid, live)
    for it in items:
        it["export_command"] = submitter.export_command(cid, it["path"], it["version"] or live or "")
    return {"challenge": cid, "name": challenges.name(cid), "live_version": live,
            "roots": [str(p) for p in challenges.prepared_roots()], "items": items}


@app.get("/api/submission/hotkeys")
def submission_hotkeys():
    signers = submitter.running_signers()
    data = registrar.list_wallets()
    addrs = [hk["ss58"] for w in data for hk in w["hotkeys"]]
    try:
        uids = chain.hotkey_uids(NETUID, addrs + [s for s in signers if s not in addrs])
    except Exception:
        uids = {}
    rows = []
    for w in data:
        for hk in w["hotkeys"]:
            rows.append({"wallet": w["name"], "name": hk["name"], "ss58": hk["ss58"],
                         "uid": uids.get(hk["ss58"]), "signer": hk["ss58"] in signers,
                         "signer_command": submitter.signer_command(w["name"], hk["name"])})
    known = {r["ss58"] for r in rows}
    for ss58 in signers:
        if ss58 not in known:
            rows.append({"wallet": None, "name": None, "ss58": ss58, "uid": uids.get(ss58),
                         "signer": True, "signer_command": None})
    return {"hotkeys": rows, "signers_running": len(signers)}


class SubmitReq(BaseModel):
    kind: str = Field(pattern="^(stage|preflight|submit)$")
    challenge: str | None = None
    folder: str
    hotkey: str
    rail: str = Field(default="auto", pattern="^(auto|tao|gamma)$")


@app.post("/api/submission/run")
def submission_run(req: SubmitReq):
    cid = _challenge(req.challenge)
    door = submitter.door_status(cid)
    # Only folders whose recipe was built for this challenge are listed, so a kit can't go to another challenge's door.
    prepared = {p["path"]: p for p in submitter.list_prepared(cid, door["version"])}
    item = prepared.get(req.folder)
    if not item:
        raise HTTPException(404, f"That folder is not a prepared {challenges.name(cid)} envelope.")
    if not item["ready"]:
        raise HTTPException(409, "Not submittable: " + " ".join(item["warnings"]))
    if not door.get("open"):
        raise HTTPException(409, door.get("error") or f"Door v{door['version']} is closed to new submissions.")
    signers = submitter.running_signers()
    if req.hotkey not in signers:
        raise HTTPException(409, "No carbon-miner-signer is running for that hotkey. Start it in your terminal first.")
    if req.kind == "submit" and chain.hotkey_uids(NETUID, [req.hotkey]).get(req.hotkey) is None:
        raise HTTPException(409, "That hotkey is not registered on SN116; the door would refuse it. Register it first.")
    try:
        submitter.job.start(req.kind, cid, req.folder, item["version"], req.hotkey, req.rail, signers[req.hotkey])
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return submitter.job.snapshot()


@app.get("/api/submission/job")
def submission_job():
    return submitter.job.snapshot()


@app.post("/api/submission/cancel")
def submission_cancel():
    submitter.job.cancel()
    return submitter.job.snapshot()


@app.get("/api/submission/history")
def submission_history():
    return {"items": submitter.history()}


# ---------- dominance (all challenges) ----------

import dominance  # noqa: E402


@app.get("/api/dominance")
def dominance_view(challenge: str | None = None):
    my_coldkeys = {w["coldkey"]: w["name"] for w in registrar.list_wallets() if w["coldkey"]}
    try:
        view = cached("dominance", 120, lambda: dominance.build(fetch_json, my_coldkeys, NETUID))
    except Exception as exc:
        raise HTTPException(502, f"Dominance read failed: {exc}")
    cid = _challenge(challenge)
    return {**view, "focus": cid, "focus_name": challenges.name(cid)}


# ---------- challenges (the list this dashboard manages) ----------

def _boards():
    return cached("boards", 120, lambda: dominance.load_boards(fetch_json)[0])


@app.get("/api/challenges")
def challenges_view():
    """Every SN116 challenge with a finney door, the managed ones first, each with its king and my best rank."""
    managed = challenges.managed()
    doors = challenges.with_door()
    names = challenges.feed_names()
    try:
        boards = {b["challenge"]: b for b in _boards()}
        feed_error = None
    except Exception as exc:
        boards, feed_error = {}, f"Carbon feed not read: {exc}"
    mine = _my_hotkeys()
    watched = (alerts.watcher.status().get("state") or {}).get("managed") or {}
    kits: dict[str, int] = {}
    for cid in managed:
        try:
            kits[cid] = len(submitter.list_prepared(cid, None))
        except Exception:
            pass
    rows = []
    for cid in sorted(set(doors) | set(boards)):
        b, d, n = boards.get(cid), doors.get(cid), names.get(cid) or {}
        if not b and cid not in managed and not n:
            continue  # an old door of a retired challenge
        my = sorted((e for e in (b or {}).get("entries", []) if e["hotkey"] in mine), key=lambda e: e["rank"] or 999)
        rows.append({
            "id": cid,
            "name": challenges.name(cid),
            "full_name": challenges.full_name(cid),
            "about": n.get("about"),
            "status": n.get("status"),
            "order": n.get("order", 99),
            "managed": cid in managed,
            "live": bool(b),
            "version": (b or {}).get("version") or (d or {}).get("version"),
            "door": {"version": d["version"], "url": d["intake_url"],
                     "open": ((watched.get(cid) or {}).get("door") or {}).get("open")} if d else None,
            "king": (b or {}).get("king"),
            "king_mine": mine.get((b or {}).get("king")),
            "king_total": (b or {}).get("king_total"),
            "to_beat": (b or {}).get("to_beat"),
            "crowned_utc": (b or {}).get("crowned_utc"),
            "graded": (b or {}).get("graded"),
            "ranked": len((b or {}).get("entries", [])),
            "my": [{"hotkey": e["hotkey"], "name": mine[e["hotkey"]], "rank": e["rank"], "score": e["score"]} for e in my],
            "kits": kits.get(cid),
        })
    rows.sort(key=lambda r: (managed.index(r["id"]) if r["managed"] else 999, r["order"], r["name"]))
    return {"managed": managed, "default": managed[0] if managed else None, "challenges": rows,
            "feed_error": feed_error, "prepared_roots": [str(p) for p in challenges.prepared_roots()]}


class ManagedReq(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=40)


@app.post("/api/challenges/managed")
def challenges_set(req: ManagedReq):
    try:
        challenges.set_managed(req.ids)
    except challenges.UnknownChallenge as exc:
        raise HTTPException(409, str(exc))
    threading.Thread(target=alerts.watcher.check, daemon=True).start()  # remember the new ones' state now
    return challenges_view()


# ---------- burned TAO (exam fees and registrations, read from the chain) ----------

import burns  # noqa: E402


def _tao_usd():
    try:
        return cached("tao_usd", 600, lambda: fetch_json(f"{BOARD_BASE}/data/fees.json").get("tao_usd"))
    except Exception:
        return None


@app.on_event("startup")
def _start_burns():
    burns.scanner.start(registrar.list_wallets)


@app.on_event("shutdown")
def _stop_burns():
    burns.scanner.stop()


@app.get("/api/burns")
def burns_view():
    return burns.view(_my_hotkeys(), challenges.name, _tao_usd())


@app.post("/api/burns/refresh")
def burns_refresh():
    """Look at the chain now instead of at the next 10-minute round."""
    burns.scanner.kick()
    return burns.view(_my_hotkeys(), challenges.name, _tao_usd())


# ---------- alerts (Telegram + dashboard) ----------

import alerts  # noqa: E402
import shares  # noqa: E402


def _my_hotkeys() -> dict[str, str]:
    return {hk["ss58"]: f"{w['name']}/{hk['name']}" for w in registrar.list_wallets() for hk in w["hotkeys"]}


@app.on_event("startup")
def _start_alerts():
    alerts.watcher.start(_my_hotkeys)
    shares.recorder.start()


@app.on_event("shutdown")
def _stop_alerts():
    alerts.watcher.stop()
    shares.recorder.stop()


@app.get("/api/alerts")
def alerts_view():
    settings = alerts.load_settings()
    return {
        "telegram": {"configured": alerts.telegram.configured(), "last_ok": alerts.telegram.last_ok,
                     "last_error": alerts.telegram.last_error},
        "watcher": {**alerts.watcher.status(), "interval_s": settings["interval_s"]},
        "rules": [{"id": k, "label": v, "telegram": settings["telegram"].get(k, False)} for k, v in alerts.RULES.items()],
        "events": alerts.events(),
    }


class AlertRules(BaseModel):
    telegram: dict[str, bool] = Field(default_factory=dict)
    interval_s: int | None = Field(default=None, ge=30, le=3600)


@app.post("/api/alerts/settings")
def alerts_settings(req: AlertRules):
    s = alerts.load_settings()
    s["telegram"].update({k: v for k, v in req.telegram.items() if k in alerts.RULES})
    if req.interval_s:
        s["interval_s"] = req.interval_s
    alerts.save_settings(s)
    return alerts_view()


@app.post("/api/alerts/test")
def alerts_test():
    if not alerts.telegram.configured():
        raise HTTPException(409, "Telegram isn't set up: add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to dashboard/.env.")
    st = alerts.watcher.status().get("state")
    e = alerts.notify("test", "🔔 TEST alert from the SN116 dashboard",
                      alerts.watching(st),
                      force_telegram=True)
    if not e["telegram"] == "sent":
        raise HTTPException(502, f"Telegram send {e['telegram']}")
    return alerts_view()


@app.post("/api/alerts/check")
def alerts_check():
    alerts.watcher.check()
    return alerts_view()


# ---------- epoch status (submission page) ----------

from datetime import datetime, timedelta, timezone  # noqa: E402

CARBON_EPOCH_BLOCKS = 360  # Carbon dates crowns by block // 360


def _epoch_view(cid: str):
    e = dict(cached("epoch_chain", 6, lambda: chain.epoch_status(NETUID)))
    e["challenge"], e["name"] = cid, challenges.name(cid)
    block, bs = e["block"], e["block_seconds"]
    now = datetime.fromtimestamp(e["block_time_ms"] / 1000, timezone.utc) if e["block_time_ms"] else datetime.now(timezone.utc)
    fmt = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    e["block_utc"] = fmt(now)
    e["next_step_utc"] = fmt(now + timedelta(seconds=e["blocks_left"] * bs))
    e["last_step_utc"] = fmt(now - timedelta(seconds=e["blocks_since"] * bs))
    e["epochs_per_day"] = 86400 / e["epoch_seconds"]
    ce = block // CARBON_EPOCH_BLOCKS
    into = block % CARBON_EPOCH_BLOCKS
    e["carbon"] = {"epoch": ce, "blocks_into": into, "blocks_left": CARBON_EPOCH_BLOCKS - into,
                   "next_utc": fmt(now + timedelta(seconds=(CARBON_EPOCH_BLOCKS - into) * bs))}

    king = None
    try:
        _, board = _board(cid)
        launch = board.get("launch") or {}
        k = board.get("king") or {}
        crowned = launch.get("crowned_utc")
        since = launch.get("king_since_epoch")
        king = {"hotkey": k.get("hotkey"), "total": k.get("value"), "to_beat": launch.get("to_beat"),
                "since_epoch": since, "crowned_utc": crowned,
                "epochs_held": ce - since if since is not None else None}
        if crowned:
            c = datetime.fromisoformat(crowned.replace("Z", "+00:00"))
            held_h = (now - c).total_seconds() / 3600
            halvings = max(0, int(held_h // 24))
            king.update(held_hours=round(held_h, 2), share_now=0.5 ** halvings,
                        next_halving_utc=fmt(c + timedelta(hours=24 * (halvings + 1))))
        net = cached("network_owners", 300, _network_owners)
        uid = net["uid_of"].get(k.get("hotkey"))
        rewards = cached("rewards", 60, lambda: chain.subnet_rewards(NETUID))
        if uid is not None and uid < len(rewards["emission_alpha"]):
            king.update(uid=uid, alpha_last_epoch=rewards["emission_alpha"][uid],
                        alpha_price_tao=rewards["alpha_price_tao"])
    except Exception as exc:
        king = {"error": str(exc)}
    e["king"] = king
    return e


@app.get("/api/submission/epoch")
def submission_epoch(challenge: str | None = None):
    cid = _challenge(challenge)
    try:
        return cached(f"epoch:{cid}", 6, lambda: _epoch_view(cid))
    except Exception as exc:
        raise HTTPException(502, f"Epoch read failed: {exc}")


# ---------- challenge shares (leaderboard) ----------

def _shares_view():
    boards = []
    try:
        boards, _ = dominance.load_boards(fetch_json)
    except Exception:
        pass
    price = None
    try:
        price = cached("rewards", 60, lambda: chain.subnet_rewards(NETUID))["alpha_price_tao"]
    except Exception:
        pass
    return shares.view(price, boards)


@app.get("/api/shares")
def shares_view():
    try:
        return cached("shares", 30, _shares_view)
    except Exception as exc:
        raise HTTPException(502, f"Shares read failed: {exc}")
