# SN116 Ribbed Bracket miner dashboard

Left sidebar + right content, night theme. Two pages:

- **Registration**: live SN116 burn / slots / block, manual registration of one hotkey,
  auto registration (polls the burn and registers queued hotkeys when burn ≤ your max), and a
  table of every local hotkey with its UID.
- **Submission**: lists prepared versions (folders under `PREPARED_ROOTS`, default
  `/root/sn116/rb22_practice`, holding an exported `recipe.json` + `source-envelope.json`),
  flags stale or wrong-version envelopes, runs a free door/fee check, and submits the chosen
  folder with Carbon's `scripts/submit_v3_mainnet.py --envelope-dir`. Signing and the fee go
  through your own `carbon-miner-signer` (started in your terminal; the dashboard detects it via
  `~/.carbon/signer/<hotkey>.sock` and never sees the hotkey or its password). History is kept in
  `backend/data/submissions.jsonl`. The newest clean export is selected by default.
  - **Epoch status** (`/api/submission/epoch`): a live countdown to SN116's next chain epoch (the emission
    payout, every 360 blocks ≈ 72 min, taken from `LastMechansimStepBlock` on chain), Carbon's epoch counter
    (block ÷ 360, which the board's "since epoch" uses), and the king's crown clock: time held, current pay
    share, time until it halves, and what it earned last epoch.
- **Leaderboard**: the Ribbed Bracket ladder from Carbon's public dashboard feed
  (`dashboard.carbonphysics.ai/data/v2/f08-ribbed-bracket-*.json`, newest version), with UIDs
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

- **Alerts** (`#/alerts`): a watcher inside the API checks Carbon's feed, the Ribbed Bracket door and the chain
  every 60 s (read-only) and alerts on: a new Ribbed Bracket version or door, the door opening or closing, a king
  change, the king raising its own score, your hotkeys appearing or moving on the board, challenges added or retired,
  challenge shares moving (new weights live, a slot moving ≥ 1 pp, a new challenge's first slot), and the result of a submission sent from the dashboard. Every alert is listed on the page; ticked rules also go to
  Telegram (same bot as SN67). State is kept in `backend/data/alerts-state.json`, so a restart doesn't repeat alerts;
  history in `backend/data/alerts.jsonl`. The sidebar shows a count of unseen alerts.

### Telegram

`cp .env.example .env` and fill in `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (the SN67 values work). The file is
re-read on every send, so no restart is needed. "Send test message" on the Alerts page checks delivery.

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
`CARBON_ROOT` (/root/sn116/Carbon), `PREPARED_ROOTS` (colon-separated folders to scan).

## Safety

- Both servers bind to 127.0.0.1 only. Do not expose port 8116: it can spend TAO.
- Manual mode refuses to send when the live burn is above your max.
- Auto mode keeps the password in backend memory until it stops or finishes; total spend is
  capped at max burn × max registrations. btcli re-checks balance before signing.
