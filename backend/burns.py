"""TAO burned for this mining: the exam fee burns and the registration burns of my hotkeys on SN116.

Everything is read from the chain, so it does not depend on what this machine remembers:
  exam fee      A fee burn is a transaction signed by the miner hotkey. Each hotkey's transaction count (nonce)
                is followed back to the blocks where it grew (halving the block range each time); every
                transaction found there is kept. One with an AddStakeBurn event on netuid 116 is a burn: the
                event gives the TAO and the Alpha burned, and its amount must match the signed call. The Carbon
                remark in the same transaction names the challenge. The others (a failed burn, a transfer, a
                transaction on another subnet) are kept as "no burn".
  registration  For each of my hotkeys registered now: the block it registered at, then that block's transfer
                from the coldkey to the subnet account. A hotkey that left the subnet before the dashboard first
                saw it is not found (the coldkeys sign too many other transactions to follow them the same way).

The usual node keeps about 3 days of state; older blocks are asked from the archive node, slowly, because it
rate-limits. Work is kept in data/burns.json: the rows, the transaction count already followed per hotkey, and
the block ranges still to search, so a scan that stops carries on where it was and each transaction is read once.
Carbon's fee poster records (~/.carbon/fee-burns) only add two notes: a burn paid and not yet used for a
submit, and a last attempt that failed.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import chain

NETUID = 116
ARCHIVE_URL = os.environ.get("ARCHIVE_RPC_URL", "https://archive.chain.opentensor.ai:443")
FEE_BURN_DIR = Path(os.environ.get("CARBON_FEE_BURN_DIR", Path.home() / ".carbon" / "fee-burns"))
LEDGER = Path(__file__).parent / "data" / "burns.json"
RECORD_SCHEMA = "carbon.miner.fee-burn-post.v1"
INTERVAL_S = 600

_EVENTS_KEY = "0x" + (chain._twox128(b"System") + chain._twox128(b"Events")).hex()
_TS_KEY = "0x" + (chain._twox128(b"Timestamp") + chain._twox128(b"Now")).hex()
_ACCOUNT = chain._twox128(b"System") + chain._twox128(b"Account")
_SUBNET_ACCOUNT = b"modlsubtensr"      # the pallet account a registration's TAO is moved to
_FEE_PAID = b"\x06\x00"                # TransactionPayment.TransactionFeePaid {who, actual_fee, tip}
_FAILED = b"\x00\x01"                  # System.ExtrinsicFailed
_REMARK = b"carbon.fee.v"              # carbon.fee.v2|<netuid>|<challenge_id>|<receiver>|<hotkey>
_NET = NETUID.to_bytes(2, "little")


RECENT_BLOCKS = 14_400                 # 2 days: state the usual node surely still has
PACE_S = 0.5                           # at most one request per this many seconds: the public nodes rate-limit
BATCH = 40                             # calls per request
SPLIT = 8                              # each search step cuts a block range into this many parts
_last_request = [0.0]
_head = [0]


class Busy(RuntimeError):
    """A node keeps refusing (rate limit): stop asking for this round."""


def _post(payload, old: bool = False):
    """One HTTP request to the usual node, or to the archive node for `old` state."""
    body = json.dumps(payload).encode()
    for wait in (10, 20, 40, None):
        time.sleep(max(0.0, _last_request[0] + PACE_S - time.time()))
        _last_request[0] = time.time()
        try:
            req = urllib.request.Request(ARCHIVE_URL if old else chain.RPC_URL, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            if wait is None:
                raise Busy("the node is rate-limiting") from exc
            time.sleep(wait)
    return None


def _call(method: str, params: list, old: bool = False):
    data = _post({"id": 1, "jsonrpc": "2.0", "method": method, "params": params}, old)
    if "error" in data:
        raise RuntimeError(data["error"])
    return data["result"]


def _batch(calls: list[tuple[str, list]], old: bool = False, size: int = BATCH) -> list:
    """Many calls in few requests; results in the order of `calls`."""
    out = []
    for i in range(0, len(calls), size):
        chunk = calls[i : i + size]
        data = _post([{"id": n, "jsonrpc": "2.0", "method": m, "params": p} for n, (m, p) in enumerate(chunk)], old)
        if not isinstance(data, list):
            raise RuntimeError((data or {}).get("error") or "the node refused a batch")
        by_id = {d.get("id"): d for d in data}
        for n in range(len(chunk)):
            d = by_id.get(n) or {"error": "no answer"}
            if "error" in d:
                raise RuntimeError(d["error"])
            out.append(d["result"])
    return out


def _hashes(blocks: list[int]) -> dict[int, str]:
    uniq = sorted(set(blocks))
    out: dict[int, str] = {}
    for i in range(0, len(uniq), 200):
        chunk = uniq[i : i + 200]
        for block, h in zip(chunk, _call("chain_getBlockHash", [chunk])):
            if not h:
                raise RuntimeError(f"block {block} is not on chain")
            out[block] = h
    return out


def _states(reads: list[tuple[str, int]], size: int = BATCH) -> list:
    """Storage values as they were after a block: [(storage key, block)] -> [value]."""
    if not reads:
        return []
    hashes = _hashes([b for _, b in reads])
    out: list = [None] * len(reads)
    for old in (False, True):
        idx = [i for i, (_, b) in enumerate(reads) if (b < _head[0] - RECENT_BLOCKS) == old]
        if not idx:
            continue
        calls = [("state_getStorage", [reads[i][0], hashes[reads[i][1]]]) for i in idx]
        try:
            values = _batch(calls, old, size)
        except RuntimeError as exc:
            if old or isinstance(exc, Busy) or "discarded" not in str(exc):
                raise
            values = _batch(calls, True, size)  # the usual node has pruned it after all
        for i, v in zip(idx, values):
            out[i] = v
    return out


def _state(key: str, block: int):
    return _states([(key, block)])[0]


def _blocks(blocks: list[int]) -> dict[int, dict]:
    """Blocks with their extrinsics, raw events and time."""
    out: dict[int, dict] = {}
    uniq = sorted(set(blocks))
    for i in range(0, len(uniq), 4):
        chunk = uniq[i : i + 4]
        hashes = _hashes(chunk)
        bodies = _batch([("chain_getBlock", [hashes[b]]) for b in chunk])
        states = _states([(k, b) for b in chunk for k in (_EVENTS_KEY, _TS_KEY)])
        for n, b in enumerate(chunk):
            events, ms = states[2 * n], states[2 * n + 1]
            if not bodies[n] or not events:
                raise RuntimeError(f"block {b}: not read")
            out[b] = {"extrinsics": [bytes.fromhex(x[2:]) for x in bodies[n]["block"]["extrinsics"]],
                      "events": bytes.fromhex(events[2:]), "ms": chain._le_int(ms)}
    return out


def _utc(ms: int | None) -> str | None:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ms else None


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _phase(index: int) -> bytes:
    return b"\x00" + index.to_bytes(4, "little")  # Phase::ApplyExtrinsic(index)


def _find_all(data: bytes, pattern: bytes):
    j = data.find(pattern)
    while j >= 0:
        yield j
        j = data.find(pattern, j + 1)


def _u64(data: bytes, at: int) -> int:
    return int.from_bytes(data[at : at + 8], "little")


def _network_fee(events: bytes, index: int, who: bytes) -> int | None:
    j = events.find(_phase(index) + _FEE_PAID + who)
    return _u64(events, j + 7 + 32) if j >= 0 else None


def _account_key(ss58: str) -> str:
    return "0x" + (_ACCOUNT + chain._blake2_128concat(chain.ss58_to_pubkey(ss58))).hex()


def _nonce(raw: str | None) -> int:
    return int.from_bytes(bytes.fromhex(raw[2:])[:4], "little") if raw else 0


def read_transactions(ss58: str, block: int, b: dict, expected: int) -> list[dict]:
    """The transactions this account signed in one block (`b`, from _blocks), each as a ledger row."""
    pub, ev = chain.ss58_to_pubkey(ss58), b["events"]
    rows = []
    for index, xt in enumerate(b["extrinsics"]):
        if xt.find(b"\x84\x00" + pub, 0, 40) < 0:  # a signed extrinsic whose signer is this account
            continue
        phase = _phase(index)
        # every `<account><netuid 116><amount>` in the signed call is a possible add_stake_burn(hotkey, netuid, amount)
        burned = []
        for j in _find_all(xt, _NET):
            if j < 32:
                continue
            who, amount = xt[j - 32 : j], xt[j + 2 : j + 10]
            # AddStakeBurn {netuid, hotkey, amount, alpha}: emitted only when the burn went through
            burned += [(_u64(ev, k + 34), _u64(ev, k + 42)) for k in _find_all(ev, _NET + who + amount)
                       if ev[k - 7 : k - 2] == phase]
        burned = list(dict.fromkeys(burned))
        remark = xt.find(_REMARK)
        parts = xt[remark:].split(b"|") if remark >= 0 else []
        challenge = parts[2].decode("ascii", "replace") if len(parts) >= 5 and parts[1] == str(NETUID).encode() else None
        failed = (phase + _FAILED) in ev
        row = {"id": f"{block}-{index}", "hotkey": ss58, "block": block, "index": index, "time_utc": _utc(b["ms"]),
               "network_fee_rao": _network_fee(ev, index, pub), "challenge": challenge, "failed": failed}
        if burned and not failed:
            row.update(kind="exam_fee", tao_rao=sum(a for a, _ in burned), alpha_rao=sum(a for _, a in burned))
        else:
            row.update(kind="no_burn", tao_rao=0, alpha_rao=None,
                       what=("failed fee burn" if remark >= 0 else "failed transaction") if failed
                       else ("fee transaction with no burn event" if remark >= 0 else "other transaction"))
        rows.append(row)
    if len(rows) != expected:
        raise RuntimeError(f"block {block}: {expected} transaction(s) by {ss58[:8]}… expected, {len(rows)} found")
    return rows


def read_registration(hotkey: str, coldkey: str | None, uid: int) -> dict | None:
    """The registration burn of a hotkey that holds `uid` now. None when the chain has no registration extrinsic."""
    block = chain._le_int(_call("state_getStorage", [chain._key("BlockAtRegistration", chain._u16(NETUID), chain._u16(uid))]))
    if not block:
        return None
    b = _blocks([block])[block]
    ev, pub = b["events"], chain.ss58_to_pubkey(hotkey)
    # NeuronRegistered(netuid, uid, hotkey) tells which extrinsic of the block registered it
    index = next((int.from_bytes(ev[j - 6 : j - 2], "little") for j in _find_all(ev, _NET + chain._u16(uid) + pub)
                  if ev[j - 7] == 0), None)
    if index is None:
        return None
    row = {"id": f"reg-{block}-{index}", "kind": "registration", "hotkey": hotkey, "uid": uid, "block": block,
           "index": index, "time_utc": _utc(b["ms"]), "alpha_rao": None, "network_fee_rao": None,
           "challenge": None, "failed": False, "estimate": False}
    if coldkey:
        payer = chain.ss58_to_pubkey(coldkey)
        paid = [_u64(ev, j + 64) for j in _find_all(ev, payer + _SUBNET_ACCOUNT) if ev[j - 7 : j - 2] == _phase(index)]
        if paid:
            row["tao_rao"] = sum(paid)
            row["network_fee_rao"] = _network_fee(ev, index, payer)
            return row
    # No transfer found (another runtime layout or an unknown coldkey): the burn price one block earlier.
    row["tao_rao"] = chain._le_int(_state(chain._key("Burn", chain._u16(NETUID)), block - 1)) or 0
    row["estimate"] = True
    return row


# ---------- ledger ----------

def _load() -> dict:
    try:
        doc = json.loads(LEDGER.read_text())
    except (FileNotFoundError, ValueError):
        doc = {}
    return {"rows": doc.get("rows") or {}, "followed": doc.get("followed") or {}, "ranges": doc.get("ranges") or []}


def _save(doc: dict):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, sort_keys=True))
    os.replace(tmp, LEDGER)


def poster_records() -> list[dict]:
    """Carbon's fee poster records on this machine (one per hotkey and challenge)."""
    out = []
    for path in sorted(FEE_BURN_DIR.glob("fee-burn-*.json")):
        try:
            rec = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        if isinstance(rec, dict) and rec.get("schema") == RECORD_SCHEMA and rec.get("netuid") == NETUID:
            unspent = [u["extrinsic_id"] for u in rec.get("unspent", []) if isinstance(u, dict) and u.get("extrinsic_id")]
            out.append({"hotkey": rec.get("hotkey"), "challenge": rec.get("challenge_id"), "state": rec.get("state"),
                        "error": rec.get("error"), "updated_utc": rec.get("updated_at"), "unspent": unspent,
                        "ids": [x for x in rec.get("seen_extrinsic_ids", []) if isinstance(x, str)] + unspent})
    return out


class Scanner:
    """Keeps the ledger up to date in the background: every INTERVAL_S seconds, and when kicked."""

    def __init__(self):
        self._stop = threading.Event()
        self._kick = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._wallets = lambda: []
        self.state = {"running": False, "progress": None, "errors": [], "checked_utc": None, "accounts": {}, "uids": {}}

    def start(self, wallets_fn):
        self._wallets = wallets_fn
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._kick.set()

    def kick(self):
        self._kick.set()

    def _loop(self):
        while not self._stop.is_set():
            self.scan()
            self._kick.wait(INTERVAL_S)
            self._kick.clear()

    def scan(self) -> dict:
        with self._lock:
            self.state.update(running=True, progress="Reading my accounts")
            errors: list[str] = []
            try:
                self._scan(errors)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Chain not read: {exc}")
            self.state.update(running=False, progress=None, errors=errors, checked_utc=_now())
            return self.state

    def _scan(self, errors: list[str]):
        wallets = self._wallets()
        owner = {hk["ss58"]: w.get("coldkey") for w in wallets for hk in w["hotkeys"]}
        label = {hk["ss58"]: f"{w['name']}/{hk['name']}" for w in wallets for hk in w["hotkeys"]}
        doc = _load()
        head_hash = _call("chain_getFinalizedHead", [])
        head = _head[0] = int(_call("chain_getHeader", [head_hash])["number"], 16)
        keys = {hk: _account_key(hk) for hk in owner}
        res = _call("state_queryStorageAt", [list(keys.values()), head_hash]) if keys else []
        at_head = {k: v for k, v in res[0]["changes"]} if res else {}
        acct = {}
        for hk, key in keys.items():
            raw = bytes.fromhex((at_head.get(key) or "0x")[2:])
            acct[hk] = {"nonce": int.from_bytes(raw[0:4], "little") if raw else 0,
                        "free_rao": _u64(raw, 16) if len(raw) >= 24 else 0}
        self.state["accounts"] = acct

        # New transactions since the last scan become block ranges to search: (lo, hi] with the count at each end.
        for hk in owner:
            done = doc["followed"].get(hk) or {"nonce": 0, "block": 0}
            if acct[hk]["nonce"] > done["nonce"]:
                doc["ranges"].append({"hotkey": hk, "lo": done["block"], "n_lo": done["nonce"],
                                      "hi": head, "n_hi": acct[hk]["nonce"]})
                doc["followed"][hk] = {"nonce": acct[hk]["nonce"], "block": head}
        _save(doc)
        try:
            self._search(doc)
        except Busy as exc:
            errors.append(f"Not every transaction is read yet: {exc}. The scan carries on in {INTERVAL_S // 60} min.")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Not every transaction is read yet: {exc}")
        _save(doc)

        self.state["progress"] = "Reading registrations"
        try:
            uids = chain.hotkey_uids(NETUID, list(owner))
            self.state["uids"] = uids
        except Exception as exc:  # noqa: BLE001
            uids = {}
            errors.append(f"Registered hotkeys not read: {exc}")
        for hk, uid in uids.items():
            if uid is None or any(r["kind"] == "registration" and r["hotkey"] == hk and r.get("uid") == uid
                                  for r in doc["rows"].values()):
                continue
            try:
                row = read_registration(hk, owner[hk], uid)
                if row:
                    doc["rows"].setdefault(row["id"], row)
                    _save(doc)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Registration of {label[hk]} not read: {exc}")


    def _search(self, doc: dict):
        """Cut every range into SPLIT parts until one block is left, then read that block's transactions."""
        recent = _head[0] - RECENT_BLOCKS
        while doc["ranges"] and not self._stop.is_set():
            left = sum(r["n_hi"] - r["n_lo"] for r in doc["ranges"])
            wide = [r for r in doc["ranges"] if r["hi"] - r["lo"] > 1]
            if wide:
                self.state["progress"] = f"Finding the blocks of {left} transaction(s)"
                cuts = []
                for r in wide:
                    span = r["hi"] - r["lo"]
                    pts = {r["lo"] + span * i // SPLIT for i in range(1, SPLIT)}
                    if r["lo"] < recent < r["hi"]:
                        pts.add(recent)  # so the last 2 days are answered by the usual node
                    cuts.append(sorted(pts - {r["lo"], r["hi"]}))
                values = iter(_states([(_account_key(r["hotkey"]), b) for r, pts in zip(wide, cuts) for b in pts]))
                parts = []
                for r, pts in zip(wide, cuts):
                    edges = [(r["lo"], r["n_lo"])] + [(b, _nonce(next(values))) for b in pts] + [(r["hi"], r["n_hi"])]
                    if any(a[1] > b[1] for a, b in zip(edges, edges[1:])):
                        raise RuntimeError("the nodes disagree on a transaction count; trying again next round")
                    parts += [{"hotkey": r["hotkey"], "lo": a[0], "n_lo": a[1], "hi": b[0], "n_hi": b[1]}
                              for a, b in zip(edges, edges[1:]) if b[1] > a[1]]
                doc["ranges"] = [r for r in doc["ranges"] if r["hi"] - r["lo"] == 1] + parts
                _save(doc)
                continue
            self.state["progress"] = f"Reading {left} transaction(s)"
            doc["ranges"].sort(key=lambda r: -r["hi"])  # newest first
            batch = doc["ranges"][:4]
            blocks = _blocks([r["hi"] for r in batch])
            for r in batch:
                for row in read_transactions(r["hotkey"], r["hi"], blocks[r["hi"]], r["n_hi"] - r["n_lo"]):
                    doc["rows"][row["id"]] = row
            doc["ranges"] = doc["ranges"][len(batch):]
            _save(doc)


scanner = Scanner()


def view(names: dict[str, str], challenge_name, tao_usd: float | None = None) -> dict:
    """The ledger with its totals. `names`: hotkey ss58 -> wallet/hotkey; `challenge_name`: id -> short name."""
    doc, st, records = _load(), scanner.state, poster_records()
    if any(eid not in doc["rows"] for rec in records for eid in rec["ids"]) and not st["running"]:
        scanner.kick()  # the fee poster knows a burn the ledger does not hold yet
    unspent = {eid for rec in records for eid in rec["unspent"]}
    t = lambda rao: (rao or 0) / chain.RAO  # noqa: E731
    rows = [{
        "id": r["id"], "kind": r["kind"], "hotkey": r["hotkey"], "name": names.get(r["hotkey"]),
        "challenge": r.get("challenge"), "challenge_name": challenge_name(r["challenge"]) if r.get("challenge") else None,
        "block": r["block"], "time_utc": r.get("time_utc"), "tao": t(r["tao_rao"]),
        "alpha": t(r["alpha_rao"]) if r.get("alpha_rao") is not None else None,
        "network_fee_tao": t(r["network_fee_rao"]) if r.get("network_fee_rao") is not None else None,
        "what": r.get("what"), "estimate": bool(r.get("estimate")), "unspent": r["id"] in unspent,
    } for r in sorted(doc["rows"].values(), key=lambda r: (r["block"], r["index"]), reverse=True)]
    exam = [r for r in rows if r["kind"] == "exam_fee"]
    reg = [r for r in rows if r["kind"] == "registration"]
    failed = [r for r in rows if r["kind"] == "no_burn" and r["challenge"]]  # a fee transaction that burned nothing
    burns = exam + reg
    shown = sorted(burns + failed, key=lambda r: (r["block"], r["id"]), reverse=True)
    other = len(rows) - len(shown)  # transactions of my hotkeys with no SN116 burn: other subnets, mostly

    by_challenge = []
    for cid in dict.fromkeys([r["challenge"] for r in exam] + [rec["challenge"] for rec in records]):
        mine = [r for r in exam if r["challenge"] == cid]
        stuck = next((rec for rec in records if rec["challenge"] == cid and rec["state"] == "FAILED"), None)
        by_challenge.append({
            "id": cid, "name": challenge_name(cid) if cid else "No Carbon remark", "burns": len(mine),
            "tao": sum(r["tao"] for r in mine), "alpha": sum(r["alpha"] or 0 for r in mine),
            "failed": sum(1 for r in failed if r["challenge"] == cid),
            "first_utc": mine[-1]["time_utc"] if mine else None, "last_utc": mine[0]["time_utc"] if mine else None,
            "unspent": sum(1 for r in mine if r["unspent"]),
            "last_attempt_failed": {"error": stuck["error"], "utc": stuck["updated_utc"],
                                    "hotkey": names.get(stuck["hotkey"]) or stuck["hotkey"]} if stuck else None,
        })
    by_challenge.sort(key=lambda c: -c["tao"])

    pending: dict[str, int] = {}  # transactions known from the count, not found on chain yet
    for r in doc["ranges"]:
        pending[r["hotkey"]] = pending.get(r["hotkey"], 0) + r["n_hi"] - r["n_lo"]
    by_hotkey = []
    for hk in dict.fromkeys([r["hotkey"] for r in shown] + list(pending)):
        mine = [r for r in shown if r["hotkey"] == hk]
        fees = [r for r in mine if r["kind"] == "exam_fee"]
        acct = st["accounts"].get(hk)
        free = t(acct["free_rao"]) if acct else None
        next_cost = (fees[0]["tao"] + (fees[0]["network_fee_tao"] or 0)) if fees else None  # as the latest burn
        by_hotkey.append({
            "hotkey": hk, "name": names.get(hk), "uid": st["uids"].get(hk),
            "fee_burns": len(fees), "fee_tao": sum(r["tao"] for r in fees),
            "registration_tao": sum(r["tao"] for r in mine if r["kind"] == "registration"),
            "tao": sum(r["tao"] for r in mine),
            "failed": sum(1 for r in mine if r["kind"] == "no_burn"),
            "network_fee_tao": sum(r["network_fee_tao"] or 0 for r in mine),
            "signed": acct["nonce"] if acct else None, "pending": pending.get(hk, 0),
            "free_tao": free, "next_cost_tao": next_cost,
            "burns_affordable": int(free // next_cost) if free is not None and next_cost else None,
        })
    by_hotkey.sort(key=lambda h: (-h["tao"], h["name"] or ""))

    return {
        "total_tao": sum(r["tao"] for r in burns), "exam_tao": sum(r["tao"] for r in exam),
        "registration_tao": sum(r["tao"] for r in reg), "exam_burns": len(exam), "registrations": len(reg),
        "alpha_burned": sum(r["alpha"] or 0 for r in exam),
        "network_fee_tao": sum(r["network_fee_tao"] or 0 for r in shown),
        "failed": len(failed), "other_transactions": other,
        "unspent": sum(1 for r in exam if r["unspent"]),
        "first_utc": min((r["time_utc"] for r in burns if r["time_utc"]), default=None),
        "last_utc": max((r["time_utc"] for r in burns if r["time_utc"]), default=None),
        "tao_usd": tao_usd, "by_challenge": by_challenge, "by_hotkey": by_hotkey, "rows": shown,
        "scan": {"running": st["running"], "progress": st["progress"], "errors": st["errors"],
                 "checked_utc": st["checked_utc"], "pending": sum(pending.values())},
    }
