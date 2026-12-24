# Telegram Affiliate Funnel Bot & 50/50 Split-Test Redirector

Production-ready Python 3.11+ Telegram funnel bot built with `aiogram` 3, `aiosqlite`, and `aiohttp`.

## Features
- **Deep-link Sub ID attribution**: `/start <payload>` captures sanitized `sub1` (default `organic`).
- **3-Step Interactive Quiz**:
  1. Vibe filter (`sub2`: `playful`, `bold`, `mysterious`, `sweet`)
  2. Real 1.5s typing indicator + Look filter (`sub3`: `glam`, `girl_next_door`, `alt_edge`, `luxury`)
  3. 18+ readiness gate (`ready` vs `browsing`) -> simulated search -> hero image reveal (with clean text fallback) + tracked CTA button (`sub4=quiz_reveal`)
- **Channel Join-Request Auto-Approve + DM**: Handles `ChatJoinRequest` for `PRIVATE_CHANNEL_ID`, derives `sub1` from the invite link name (fallback `join_req`), approves, and DMs a quiz-start hook.
- **Click-Out Tracking + 50/50 Split-Test Redirector (`redirector.py`)**:
  - `GET /go/<token>`: Logs click-out in SQLite, selects Offer A vs Offer B using live weights, appends mapped Sub IDs (`sub1`..`sub4` + variant `A`/`B`), returns HTTP 302.
  - `GET /r/<source>`: Generic channel/bio 50/50 split-test redirect.
  - `GET /health`: Healthcheck endpoint.
  - Falls back cleanly to direct smartlink URLs when `REDIRECT_BASE_URL` is blank.
- **One-Time 20-Minute Recovery Job (`scheduler.py`)**: Atomically claims unclicked Step 3 completions >= 20 minutes old and sends strictly one follow-up DM (`sub4=followup_1`).
- **Admin Commands (`ADMIN_IDS` only)**:
  - `/stats [days]` — Overall & per-`sub1` funnel metrics, Step 1->3 completion %, drop-off rates, click-outs, and recovery performance.
  - `/split [weight_a weight_b]` — Inspect or update live A/B split weights in SQLite without restarting.

## Deploy to Railway (Zero-Config)

This repository includes `Dockerfile` and `railway.json` preconfigured for zero-config GitHub -> Railway deployment (`DOCKERFILE` builder, `/health` healthcheck, `ON_FAILURE` restart policy, automatic `PORT` binding on `0.0.0.0`).

1. **Deploy from GitHub**: Push this folder to a GitHub repo, open Railway, and select **New Project -> Deploy from GitHub repo**.
2. **Attach Persistent Volume**: In your Railway service, open **Volumes -> Add Volume** and set the mount path to `/data`.
3. **Generate Public Domain**: Open **Settings -> Networking -> Generate Domain** to get your HTTPS URL (e.g. `https://<your-app>.up.railway.app`).
4. **Set Environment Variables** (under **Variables**):
   - `BOT_TOKEN` — BotFather API token
   - `ADMIN_IDS` — comma-separated numeric Telegram user IDs (e.g. `111111111`)
   - `PRIVATE_CHANNEL_ID` — private channel `-100...` ID (optional)
   - `DB_PATH=/data/funnel.db` — persists SQLite on the mounted Railway Volume
   - `SMARTLINK_A_URL` — primary affiliate smartlink URL
   - `SMARTLINK_B_URL` — secondary split-test smartlink URL (optional)
   - `REDIRECT_BASE_URL=https://<your-app>.up.railway.app` — your Railway public domain (or custom domain)
   - Optional: `SUB1_PARAM`..`SUB4_PARAM`, `VARIANT_PARAM` (CrakRevenue `aff_sub`..`aff_sub5` / LosPollos `s1`..`s5`), `HERO_IMAGE_URL`, `SPLIT_WEIGHT_A=50`
   - *Do not set `PORT` manually* — Railway injects `PORT` dynamically and `config.py` binds to it automatically (`PORT` -> `REDIRECT_PORT` -> `8080`).
5. **Verify**: Open `https://<your-app>.up.railway.app/health` — it should return `{"status":"ok","split_weight_a":50,"split_weight_b":50}`.

## Quick Start (Local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with BOT_TOKEN, ADMIN_IDS, SMARTLINK_A_URL, SMARTLINK_B_URL, REDIRECT_BASE_URL
python bot.py
```

Run tests:

```bash
pytest -v
```

Run the redirector standalone (optional):

```bash
python redirector.py
```
