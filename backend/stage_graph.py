"""Free: upload (stage) a prepared kit's Level-4 graph to a challenge door's workspace. No fee, no exam try.

A first preflight or submit of a kit on a door otherwise fails with construction_recipe_graph_workspace_missing.
Run with Carbon's own Python (the dashboard does): stage_graph.py <hotkey ss58> <challenge> <version> <envelope dir>
Signing goes through the miner's running carbon-miner-signer, as for a submission.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CARBON_ROOT", "/root/sn116/Carbon"))
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

if len(sys.argv) != 5:
    sys.exit("usage: stage_graph.py <hotkey ss58> <challenge> <version> <envelope dir>")
hotkey, challenge, version, env_dir = sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4])
network = "finney"
os.environ["CARBON_CHAIN_NETWORK"] = network

import submit_v3_mainnet as s  # noqa: E402
from carbon.chain import networks  # noqa: E402
from carbon.chain.external_signer import connect_signer  # noqa: E402
from carbon.chain.models import CARBON_NETUID, CARBON_NETWORK, ChainContext  # noqa: E402
from carbon.development_session.construction_recipe import ConstructionRecipe  # noqa: E402
from carbon.development_session.direct_source_submission import stage_graph_source  # noqa: E402
from carbon.development_session.direct_submission import read_intake  # noqa: E402
from carbon.development_session.research_ledger import CampaignLedger  # noqa: E402
from carbon.development_session.research_workspace import ResearchWorkspace  # noqa: E402
from carbon.level4 import staging  # noqa: E402
from carbon.reconstruction.served_recipe_contract import registered  # noqa: E402

door_url, receiver_hk = s._resolve_door(challenge, version, network, None, None)
intake = read_intake(door_url)
slug = f"{challenge}-{version}-{hashlib.sha256(hotkey.encode()).hexdigest()[:10]}"
work_root = Path.home() / ".carbon" / "v3-submit" / slug
work_root.mkdir(parents=True, exist_ok=True, mode=0o700)
recipe = ConstructionRecipe.from_dict(json.loads((env_dir / "recipe.json").read_text()))
sub_dig, manifest_bytes, documents = staging.from_envelope(json.loads((env_dir / "source-envelope.json").read_text()))
if sub_dig != recipe.to_dict()["source"]["submission_digest"]:
    sys.exit("source-envelope.json and recipe.json don't match: export the envelope again.")
contract = registered(challenge, version)
if contract.digest not in [c.get("digest") for c in intake.get("served_contracts", [])]:
    sys.exit(f"The door at {door_url} doesn't serve this Carbon checkout's contract for {challenge} {version}: "
             "update the Carbon checkout.")
signer = connect_signer(hotkey)
b = networks.BOUND
ctx = ChainContext(network=CARBON_NETWORK, endpoint=b.endpoints[0], provider=b.chain_id, genesis_hash=b.genesis_hash,
                   netuid=CARBON_NETUID)
ledger_dir = work_root / "ledger"
s._seed_prior_manifest_expectations(ledger_dir, door_url, receiver_hk, recipe, hotkey, None)
ledger = CampaignLedger(ledger_dir, generation=0)
ws = ResearchWorkspace(ledger, hotkey)
inv = {e["name"]: e["digest"] for e in ws.inventory()}
files = staging.workspace(manifest_bytes, documents)
for name, body in sorted(files.items()):
    if name != staging.WORKSPACE_MANIFEST:
        ws.put(name, body, expected_digest=inv.get(name))
ws.put(staging.WORKSPACE_MANIFEST, files[staging.WORKSPACE_MANIFEST], expected_digest=inv.get(staging.WORKSPACE_MANIFEST))
print(f"staging {sub_dig[:19]}... ({len(files)} files) on {door_url}")
r = stage_graph_source(door_url, signer, ledger=ledger, owner=hotkey, recipe=recipe,
                       contract_digest=contract.digest, receiver=receiver_hk, context=ctx)
print("stage result:", json.dumps(r, default=str)[:600])
