# SN116 miner dashboard (several challenges)

Left sidebar + right content, night theme.

## Challenges

The dashboard manages any number of SN116 challenges. `backend/challenges.py` holds the list:

- **Managed challenges** are the ones you mine. The sidebar switcher lists them with score to beat and your rank;
  the one picked there is what **Submission** and **Leaderboard** work on (remembered per browser; a link can set
  it: `#/submission?c=<challenge id>`). The alert watcher checks the door, king and your rank of every managed
  challenge.
- **Challenges page** (`#/challenges`, API `/api/challenges`): every challenge with a finney door in Carbon's
  `published_endpoints.json`, with its king, score to beat, your best rank and the number of exported kits found.
  Tick a row to manage it. The list is saved in `backend/data/challenges.json` (default: Ribbed Bracket, Cycloidal).
- To add a challenge that just opened: `git pull` in `Carbon/` (so its door is published locally), tick it on the
  Challenges page, and put its kits under a scanned folder (`PREPARED_ROOTS`, or `"prepared_roots": [...]` in
  `backend/data/challenges.json`). Only folders whose `recipe.json` names that challenge are listed for it, and the
  API refuses to send a kit to another challenge's door.
- Every challenge-specific API takes `?challenge=<id>` (`/api/leaderboard`, `/api/submission/door|prepared|epoch`,
  `/api/dominance`; `challenge` in the body of `/api/submission/run`). Without it, the first managed one is used.
- Short names for tiles and Telegram titles: `SHORT` in `backend/challenges.py`; anything else uses Carbon's name.

Pages:

- **Registration**: live SN116 burn / slots / block, manual registration of one hotkey,
  auto registration (polls the burn and registers queued hotkeys when burn ≤ your max), and a
  table of every local hotkey with its UID.
- **Submission** (for the challenge picked in the sidebar): lists prepared versions (folders under `PREPARED_ROOTS`, default
  `/root/sn116/rb22_practice:/root/sn116/cycloidal`, holding an exported `recipe.json` + `source-envelope.json`),
  flags stale or wrong-version envelopes, stages the kit on the door (free, `backend/stage_graph.py`; needed once
  per kit, else the door answers `construction_recipe_graph_workspace_missing`), runs a free door/fee check, and submits the chosen
  folder with Carbon's `scripts/submit_v3_mainnet.py --envelope-dir`. Signing and the fee go
  through your own `carbon-miner-signer` (started in your terminal; the dashboard detects it via
  `~/.carbon/signer/<hotkey>.sock` and never sees the hotkey or its password). History is kept in
  `backend/data/submissions.jsonl`. The newest clean export is selected by default.
  - **Epoch status** (`/api/submission/epoch`): a live countdown to SN116's next chain epoch (the emission
    payout, every 360 blocks ≈ 72 min, taken from `LastMechansimStepBlock` on chain), Carbon's epoch counter
    (block ÷ 360, which the board's "since epoch" uses), and the king's crown clock: time held, current pay
    share, time until it halves, and what it earned last epoch.
- **Leaderboard**: the picked challenge's ladder from Carbon's public dashboard feed
  (`dashboard.carbonphysics.ai/data/v2/<challenge>-<version>--no-class.json`, newest version), with UIDs
  read from the chain and your own hotkeys highlighted.
  - **Dominance** tab (`#/leaderboard/dominance`, API `/api/dominance`): every challenge
    board in the feed, joined with on-chain owners and per-UID incentive. Shows crowns, top-3
    finishes and incentive share per coldkey, each owner's rank on every board, each board's
    king, lead and crown age, and the crown history (the feed keeps only the last 5 changes).
    Carbon's vault UIDs are labelled and are not counted as miners.
  - **Challenge shares** tab (`#/leaderboard/shares`, API `/api/shares`): what each challenge's
    slot pays, measured every chain epoch from on-chain incentive (`backend/shares.py`).
    Slot = king UID's incentive ÷ its pay factor (0.5 per 24 h held); exact only when the UID
    holds that one crown and the epoch is ≥ 2.5 h from a crown change or halving (validators
    lag those by up to ~2 h), so multi-crown kings are shown as a group. Each epoch is checked
    against Carbon's last published table (WEIGHTS_20261219.md, fitted on-chain scale ≈ 0.778):
    the status tile flips when shares stop matching, i.e. when new weights go live. A
    3-day trend per challenge, the plan value for comparison, and α/τ per day at full pay.
    On first start it backfills ~72 epochs (the public node keeps ~3 days of state, ~1–3 min);
    then one row per epoch in `backend/data/shares.jsonl`.

- **Alerts** (`#/alerts`): a watcher inside the API checks Carbon's feed, the door of every managed challenge and the chain
  every 60 s (read-only) and alerts, per managed challenge, on: a new version or door, the door opening or closing, a king
  change, the king raising its own score, your hotkeys appearing or moving on the board; and on challenges added or retired,
  challenge shares moving (new weights live, a slot moving ≥ 1 pp, a new challenge's first slot), and the result of a submission sent from the dashboard. Every alert is listed on the page; ticked rules also go to
  Telegram (same bot as SN67). State is kept in `backend/data/alerts-state.json`, so a restart doesn't repeat alerts (a newly managed challenge is
  first only remembered: its alerts start with the next change);
  history in `backend/data/alerts.jsonl`. The sidebar shows a count of unseen alerts.

### Telegram

`cp .env.example .env` and fill in `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (the SN67 values work). The file is
re-read on every send, so no restart is needed. "Send test message" on the Alerts page checks delivery.

## Burned TAO

The `#/burned` page (and a tile on Challenges) shows what this mining has burned on SN116:

- **Exam fees**: every paid submit burns its fee in a transaction signed by the miner hotkey. The backend follows each of
  my hotkeys' transaction count (nonce) back to the blocks where it grew and reads every transaction there, so burns
  made from any machine are counted. The `AddStakeBurn` event gives the TAO and Alpha burned; the Carbon remark in the
  same transaction names the challenge. A fee transaction that failed is listed with "nothing" burned.
- **Registration**: for each hotkey registered now, the transfer to the subnet account in its registration block.
  A hotkey that left the subnet before the page first saw it is not counted.
- **Network fees** are shown apart: they are paid, not burned.

Rows are kept in `backend/data/burns.json` (with the count already followed per hotkey), so each transaction is read
once; the chain is checked every 10 minutes and on "Check the chain now". The usual node keeps about 3 days of state;
older blocks come from the archive node (`ARCHIVE_RPC_URL`). Both nodes rate-limit, so the scan batches its calls and
sends at most one request per 0.5 s; a first full scan takes about 2 minutes.

## Run

```bash
./run.sh            # API 127.0.0.1:8116, UI http://127.0.0.1:5116
```

First-time setup (already done on this machine):

```bash
cd backend && uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python fastapi "uvicorn[standard]" pexpect xxhash
cd ../frontend && npm install
```

## How it works

- `backend/chain.py` reads chain storage over plain HTTP JSON-RPC (finney), no SDK needed.
- `backend/registrar.py` runs `btcli subnets register --netuid 116 --no-prompt --json-output`
  in a pseudo-terminal and types the coldkey password into btcli's prompt. A second password
  prompt (wrong password) or any unexpected y/n question aborts the run.
- Wallets are read from `~/.bittensor/wallets` (public `*pub.txt` files only).

Settings (env vars): `NETUID` (116), `BT_NETWORK` (finney), `BT_WALLET_PATH`, `BTCLI`,
`CARBON_ROOT` (/root/sn116/Carbon), `PREPARED_ROOTS` (colon-separated folders to scan for kits of any challenge).

## Safety

- Both servers bind to 127.0.0.1 only. Do not expose port 8116: it can spend TAO.
- Manual mode refuses to send when the live burn is above your max.
- Auto mode keeps the password in backend memory until it stops or finishes; total spend is
  capped at max burn × max registrations. btcli re-checks balance before signing.
