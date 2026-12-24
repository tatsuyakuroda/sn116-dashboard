"""Read-only SN116 chain state over plain HTTP JSON-RPC (fast, no metadata download).

Storage layouts used (verified against finney):
  SubtensorModule.<Item>(netuid)            -> Identity(u16)
  SubtensorModule.Uids(netuid, hotkey)      -> Identity(u16) + Blake2_128Concat(AccountId)
"""

from __future__ import annotations

import hashlib
import json
import struct
import urllib.request

import xxhash

RPC_URL = "https://entrypoint-finney.opentensor.ai:443"
RAO = 1_000_000_000

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def rpc(method: str, params: list, url: str | None = None):
    body = json.dumps({"id": 1, "jsonrpc": "2.0", "method": method, "params": params}).encode()
    req = urllib.request.Request(url or RPC_URL, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.load(r)
    if "error" in data:
        raise RuntimeError(data["error"])
    return data["result"]


def _twox128(b: bytes) -> bytes:
    return xxhash.xxh64(b, seed=0).digest()[::-1] + xxhash.xxh64(b, seed=1).digest()[::-1]


def _blake2_128concat(b: bytes) -> bytes:
    return hashlib.blake2b(b, digest_size=16).digest() + b


def _u16(n: int) -> bytes:
    return struct.pack("<H", n)


def _key(item: str, *parts: bytes) -> str:
    return "0x" + (_twox128(b"SubtensorModule") + _twox128(item.encode()) + b"".join(parts)).hex()


def ss58_to_pubkey(addr: str) -> bytes:
    n = 0
    for c in addr:
        n = n * 58 + _B58.index(c)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    raw = b"\x00" * (len(addr) - len(addr.lstrip("1"))) + raw
    prefix_len = 1 if raw[0] < 64 else 2
    return raw[prefix_len : prefix_len + 32]


def _le_int(hex_value: str | None) -> int | None:
    if not hex_value:
        return None
    return int.from_bytes(bytes.fromhex(hex_value[2:]), "little")


SUBNET_ITEMS = {
    "burn_rao": "Burn",
    "neurons": "SubnetworkN",
    "max_uids": "MaxAllowedUids",
    "regs_this_interval": "RegistrationsThisInterval",
    "regs_this_block": "RegistrationsThisBlock",
    "registration_allowed": "NetworkRegistrationAllowed",
    "immunity_period": "ImmunityPeriod",
    "adjustment_interval": "AdjustmentInterval",
}


def subnet_state(netuid: int) -> dict:
    keys = {name: _key(item, _u16(netuid)) for name, item in SUBNET_ITEMS.items()}
    result = rpc("state_queryStorageAt", [list(keys.values())])
    values = {k: v for k, v in result[0]["changes"]} if result else {}
    out = {name: _le_int(values.get(key)) for name, key in keys.items()}
    out["registration_allowed"] = bool(out["registration_allowed"])
    out["burn_tao"] = (out["burn_rao"] or 0) / RAO
    out["block"] = int(rpc("chain_getHeader", [])["number"], 16)
    out["netuid"] = netuid
    return out


def hotkey_uids(netuid: int, hotkeys: list[str]) -> dict[str, int | None]:
    """Map each hotkey ss58 to its UID on the subnet, or None if not registered."""
    if not hotkeys:
        return {}
    keys = {hk: _key("Uids", _u16(netuid), _blake2_128concat(ss58_to_pubkey(hk))) for hk in hotkeys}
    out: dict[str, int | None] = {}
    items = list(keys.items())
    for i in range(0, len(items), 200):
        chunk = items[i : i + 200]
        result = rpc("state_queryStorageAt", [[k for _, k in chunk]])
        values = {k: v for k, v in result[0]["changes"]} if result else {}
        for hk, key in chunk:
            out[hk] = _le_int(values.get(key))
    return out


# ---------- owners (coldkeys) ----------
#   SubtensorModule.Keys(netuid, uid)        -> Identity(u16) + Identity(u16)
#   SubtensorModule.Owner(hotkey)            -> Blake2_128Concat(AccountId)   value: coldkey AccountId
#   SubtensorModule.IdentitiesV2(coldkey)    -> Blake2_128Concat(AccountId)   value: ChainIdentityV2


def pubkey_to_ss58(pub: bytes, prefix: int = 42) -> str:
    payload = bytes([prefix]) + pub
    checksum = hashlib.blake2b(b"SS58PRE" + payload, digest_size=64).digest()[:2]
    raw = payload + checksum
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\x00"))) + out


def _query_many(keys: list[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for i in range(0, len(keys), 200):
        chunk = keys[i : i + 200]
        result = rpc("state_queryStorageAt", [chunk])
        values = {k: v for k, v in result[0]["changes"]} if result else {}
        for k in chunk:
            out[k] = values.get(k)
    return out


def subnet_hotkeys(netuid: int, count: int) -> dict[int, str]:
    """UID -> hotkey ss58 for every UID on the subnet."""
    keys = {uid: _key("Keys", _u16(netuid), _u16(uid)) for uid in range(count)}
    values = _query_many(list(keys.values()))
    return {uid: pubkey_to_ss58(bytes.fromhex(values[k][2:])) for uid, k in keys.items() if values.get(k)}


def hotkey_owners(hotkeys: list[str]) -> dict[str, str | None]:
    """Hotkey ss58 -> owning coldkey ss58."""
    keys = {hk: _key("Owner", _blake2_128concat(ss58_to_pubkey(hk))) for hk in set(hotkeys)}
    values = _query_many(list(keys.values()))
    return {hk: (pubkey_to_ss58(bytes.fromhex(values[k][2:])) if values.get(k) else None) for hk, k in keys.items()}


def _read_compact(b: bytes, i: int) -> tuple[int, int]:
    mode = b[i] & 3
    if mode == 0:
        return b[i] >> 2, i + 1
    if mode == 1:
        return int.from_bytes(b[i : i + 2], "little") >> 2, i + 2
    if mode == 2:
        return int.from_bytes(b[i : i + 4], "little") >> 2, i + 4
    size = (b[i] >> 2) + 4
    return int.from_bytes(b[i + 1 : i + 1 + size], "little"), i + 1 + size


IDENTITY_FIELDS = ("name", "url", "github", "image", "discord", "description", "additional")


def coldkey_identities(coldkeys: list[str]) -> dict[str, dict]:
    """Coldkey ss58 -> on-chain identity {name, url, github, discord, description}, when one is set."""
    keys = {ck: _key("IdentitiesV2", _blake2_128concat(ss58_to_pubkey(ck))) for ck in set(coldkeys)}
    values = _query_many(list(keys.values()))
    out = {}
    for ck, k in keys.items():
        if not values.get(k):
            continue
        b, i, ident = bytes.fromhex(values[k][2:]), 0, {}
        try:
            for field in IDENTITY_FIELDS:
                n, i = _read_compact(b, i)
                ident[field] = b[i : i + n].decode("utf-8", "replace").strip()
                i += n
        except IndexError:
            pass
        ident.pop("image", None)
        ident.pop("additional", None)
        ident = {f: v for f, v in ident.items() if v and v != "~"}
        if ident:
            out[ck] = ident
    return out


# ---------- incentive / emission ----------
#   SubtensorModule.Incentive(netuid) -> Vec<u16>   (share of miner incentive, /65535)
#   SubtensorModule.Emission(netuid)  -> Vec<u64>   (alpha rao each UID got last epoch)
#   SubtensorModule.SubnetTAO / SubnetAlphaIn(netuid) -> u64  (pool reserves: alpha price = tao / alpha)


def _vec(raw: str | None, width: int) -> list[int]:
    if not raw:
        return []
    b = bytes.fromhex(raw[2:])
    n, i = _read_compact(b, 0)
    return [int.from_bytes(b[i + j * width : i + (j + 1) * width], "little") for j in range(n)]


def subnet_rewards(netuid: int) -> dict:
    """Per-UID incentive share and last-epoch emission, the tempo and the alpha price."""
    names = ["Incentive", "Emission", "SubnetTAO", "SubnetAlphaIn", "Tempo"]
    keys = {n: _key(n, _u16(netuid)) for n in names}
    v = _query_many(list(keys.values()))
    tao, alpha = _le_int(v[keys["SubnetTAO"]]) or 0, _le_int(v[keys["SubnetAlphaIn"]]) or 0
    tempo = _le_int(v[keys["Tempo"]]) or 360
    return {
        "incentive": [x / 65535 for x in _vec(v[keys["Incentive"]], 2)],
        "emission_alpha": [x / 1e9 for x in _vec(v[keys["Emission"]], 8)],
        "tempo": tempo,
        "epochs_per_day": 7200 / (tempo + 1),
        "alpha_price_tao": tao / alpha if alpha else None,
    }


# ---------- epoch timing ----------
#   SubtensorModule.LastMechansimStepBlock(netuid) -> u64  (block of the subnet's last epoch; the name's typo is the chain's)
#   SubtensorModule.Tempo(netuid)                  -> u16  (epochs run every `tempo` blocks; checked on SN116: 360 apart)
#   Timestamp.Now                                  -> u64  (ms, time of the best block)

BLOCK_SECONDS = 12


def epoch_status(netuid: int) -> dict:
    keys = {n: _key(n, _u16(netuid)) for n in ("LastMechansimStepBlock", "Tempo")}
    now_key = "0x" + (_twox128(b"Timestamp") + _twox128(b"Now")).hex()
    v = _query_many([*keys.values(), now_key])
    block = int(rpc("chain_getHeader", [])["number"], 16)
    tempo = _le_int(v[keys["Tempo"]]) or 360
    last = _le_int(v[keys["LastMechansimStepBlock"]])
    now_ms = _le_int(v[now_key])
    if last is None:
        last = block - (block + netuid + 1) % (tempo + 1)
    nxt = last + tempo
    while nxt <= block:  # a late step: the next one is still due
        nxt += tempo
    return {
        "block": block,
        "block_time_ms": now_ms,
        "block_seconds": BLOCK_SECONDS,
        "tempo": tempo,
        "last_step_block": last,
        "next_step_block": nxt,
        "blocks_since": block - last,
        "blocks_left": nxt - block,
        "epoch_seconds": tempo * BLOCK_SECONDS,
    }
