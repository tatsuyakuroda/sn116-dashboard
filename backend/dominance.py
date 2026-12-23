"""Who dominates SN116: crowns, cross-board ranks and incentive per owner (coldkey).

Sources: Carbon's public feed (every challenge board, with its last crown changes) and
the chain (hotkey -> coldkey, per-UID incentive and emission).  Read-only.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import chain

BOARD_BASE = "https://dashboard.carbonphysics.ai"
FOCUS = "f08-ribbed-bracket"
BLOCK_SECONDS = 12
EPOCH_BLOCKS = 360  # Carbon counts epochs as block // 360

# Carbon's keyless protocol vaults (docs/PROTOCOL_VAULTS.md): not miners.
VAULTS = {
    "5GL7zk9X9896u8ybV3qUtsVRMhBtTUChKyUtNJYfzsnqeXYz": "Carbon Loyalty Vault",
    "5HVHGgWc1RvFFCkS678oB4DBjR8ZumAiAFsVXDf3aJCNbY8T": "Carbon Community Treasury Vault",
}


def _vkey(v: str) -> tuple[int, ...]:
    return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))


def _parse_utc(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load_boards(fetch_json) -> tuple[list[dict], dict]:
    index = fetch_json(f"{BOARD_BASE}/data/index.json")
    try:
        names = fetch_json(f"{BOARD_BASE}/data/names.json").get("names", {})
    except Exception:
        names = {}
    newest: dict[str, dict] = {}
    for b in index["boards"]:
        cid = b["challenge"]["id"]
        if cid not in newest or _vkey(b["challenge"]["version"]) > _vkey(newest[cid]["challenge"]["version"]):
            newest[cid] = b
    refs = list(newest.values())
    with ThreadPoolExecutor(max_workers=6) as pool:
        docs = list(pool.map(lambda r: fetch_json(f"{BOARD_BASE}/data/v2/{r['slug']}.json"), refs))
    boards = []
    for ref, d in zip(refs, docs):
        cid = ref["challenge"]["id"]
        launch = d.get("launch") or {}
        king = d.get("king") or {}
        entries = [
            {"rank": e.get("rank"), "hotkey": e.get("hotkey"), "score": e.get("screening_value")}
            for e in (d.get("eligible_leaderboard") or {}).get("entries", [])
        ]
        boards.append({
            "challenge": cid,
            "version": ref["challenge"]["version"],
            "name": (names.get(cid) or {}).get("name") or cid,
            "order": (names.get(cid) or {}).get("order", 99),
            "king": king.get("hotkey"),
            "king_total": king.get("value"),
            "crowned_utc": launch.get("crowned_utc"),
            "king_since_epoch": launch.get("king_since_epoch"),
            "to_beat": launch.get("to_beat"),
            "margin": launch.get("margin"),
            "graded": (launch.get("counts") or {}).get("graded"),
            "entries": entries,
            "changes": launch.get("crown_changes") or [],
        })
    boards.sort(key=lambda b: (b["challenge"] != FOCUS, b["order"], b["name"]))
    return boards, names


def build(fetch_json, my_coldkeys: dict[str, str], netuid: int) -> dict:
    boards, _ = load_boards(fetch_json)

    # Chain: every UID's hotkey, all owners, incentive and emission.
    n = chain.subnet_state(netuid)["neurons"] or 0
    uid_hk = chain.subnet_hotkeys(netuid, n)
    rewards = chain.subnet_rewards(netuid)
    hotkeys = set(uid_hk.values())
    for b in boards:
        hotkeys |= {e["hotkey"] for e in b["entries"] if e["hotkey"]}
        for c in b["changes"]:
            hotkeys |= {h for h in (c.get("hotkey"), c.get("from_hotkey")) if h}
    owner = chain.hotkey_owners(sorted(hotkeys))
    uid_of = {hk: uid for uid, hk in uid_hk.items()}

    inc, em = rewards["incentive"], rewards["emission_alpha"]
    per_day, price = rewards["epochs_per_day"], rewards["alpha_price_tao"]

    people: dict[str, dict] = {}

    def person(ck: str) -> dict:
        return people.setdefault(ck, {
            "coldkey": ck, "vault": VAULTS.get(ck), "mine": my_coldkeys.get(ck),
            "crowns": [], "top3": 0, "ranks": {}, "uids": [], "earning_uids": [],
            "incentive": 0.0, "alpha_per_day": 0.0,
        })

    for uid, hk in uid_hk.items():
        ck = owner.get(hk)
        if not ck:
            continue
        p = person(ck)
        p["uids"].append(uid)
        if uid < len(inc) and inc[uid] > 0:
            p["earning_uids"].append(uid)
            p["incentive"] += inc[uid]
            p["alpha_per_day"] += (em[uid] if uid < len(em) else 0) * per_day

    for b in boards:
        for e in b["entries"]:
            ck = owner.get(e["hotkey"])
            if not ck:
                continue
            p = person(ck)
            if e["rank"] is not None and (b["challenge"] not in p["ranks"] or e["rank"] < p["ranks"][b["challenge"]]):
                p["ranks"][b["challenge"]] = e["rank"]
        king_ck = owner.get(b["king"])
        b["king_coldkey"] = king_ck
        b["king_uid"] = uid_of.get(b["king"])
        if king_ck:
            person(king_ck)["crowns"].append(b["challenge"])
        es = b["entries"]
        b["entry_count"] = len(es)
        b["owner_count"] = len({owner.get(e["hotkey"]) for e in es if owner.get(e["hotkey"])})
        b["gap_1_2"] = round(es[0]["score"] - es[1]["score"], 4) if len(es) > 1 and es[1]["score"] is not None else None
        b["runner_up_coldkey"] = owner.get(es[1]["hotkey"]) if len(es) > 1 else None
        b["history"] = _history(b, owner)
        del b["changes"]
        b["entries"] = len(es)

    for p in people.values():
        p["top3"] = sum(1 for r in p["ranks"].values() if r <= 3)
        p["incentive_pct"] = round(p["incentive"] * 100, 3)
        p["tao_per_day"] = p["alpha_per_day"] * price if price else None

    identities = chain.coldkey_identities([ck for ck, p in people.items() if p["ranks"] or p["incentive"]])
    for ck, p in people.items():
        p["name"] = p["vault"] or (identities.get(ck) or {}).get("name")

    relevant = [p for p in people.values() if p["ranks"] or p["incentive"] > 0 or p["mine"]]
    relevant.sort(key=lambda p: (-len(p["crowns"]), -p["top3"], -p["incentive"],
                                 min(p["ranks"].values(), default=999)))

    miner_inc = sum(p["incentive"] for p in people.values() if not p["vault"])
    vault_inc = sum(p["incentive"] for p in people.values() if p["vault"])
    crown_holders = [p for p in relevant if p["crowns"]]
    top3_owners = crown_holders[:3]
    return {
        "boards": boards,
        "focus": FOCUS,
        "owners": relevant,
        "summary": {
            "boards": len(boards),
            "crown_holders": len(crown_holders),
            "earning_coldkeys": sum(1 for p in people.values() if p["incentive"] > 0 and not p["vault"]),
            "vault_share_pct": round(vault_inc * 100, 2),
            "top3_crowns": sum(len(p["crowns"]) for p in top3_owners),
            "top3_share_of_miners_pct": round(sum(p["incentive"] for p in top3_owners) / miner_inc * 100, 1) if miner_inc else None,
            "top3": [p["coldkey"] for p in top3_owners],
            "coldkeys_on_subnet": len({owner.get(h) for h in uid_hk.values() if owner.get(h)}),
            "biggest_uid_holder": max(((ck, len(p["uids"]), p["incentive"]) for ck, p in people.items()),
                                      key=lambda x: x[1], default=None),
        },
        "rewards": {"alpha_price_tao": price, "epochs_per_day": per_day, "tempo": rewards["tempo"]},
        "history_note": "Carbon's feed keeps only each board's last 5 crown changes.",
    }


def _history(b: dict, owner: dict) -> list[dict]:
    """Crown changes oldest-first, with an estimated UTC time and the gain over the previous crown."""
    anchor = _parse_utc(b.get("crowned_utc"))
    anchor_epoch = b.get("king_since_epoch")
    rows = []
    for c in reversed(b["changes"]):
        ep = c.get("since_epoch")
        when = None
        if anchor and anchor_epoch is not None and ep is not None:
            when = (anchor + timedelta(seconds=(ep - anchor_epoch) * EPOCH_BLOCKS * BLOCK_SECONDS)).astimezone(timezone.utc)
        to_ck, from_ck = owner.get(c.get("hotkey")), owner.get(c.get("from_hotkey"))
        rows.append({
            "epoch": ep,
            "utc": when.strftime("%Y-%m-%dT%H:%MZ") if when else None,
            "hotkey": c.get("hotkey"), "coldkey": to_ck,
            "from_hotkey": c.get("from_hotkey"), "from_coldkey": from_ck,
            "total": c.get("total"),
            "kind": "self" if c.get("hotkey") == c.get("from_hotkey")
                    else ("same_owner" if to_ck and to_ck == from_ck else "takeover"),
        })
    prev = None
    for r in rows:
        r["gain"] = round(r["total"] - prev, 4) if prev is not None and r["total"] is not None else None
        prev = r["total"]
    return rows
