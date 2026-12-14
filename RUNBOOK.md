# Runbook — BookFinance (booktrading)

**Updated:** 2026-12-14  
**Tier:** A flagship  
**Default mode:** observe-only / paper. Real execution stays behind the kill
switch and the readiness gates in `docs/READINESS_CHECKLIST.md`.

Decision tree for the Polymarket paper bot: `strategy/RUNBOOK.md`.
Production host setup (Caddy, TLS, firewall, backups): `PRODUCTION.md`.

## Services

| Service | Compose name | Host address (local `docker-compose.yml`) |
|---|---|---|
| Postgres | `postgres` | internal |
| Redis | `redis` | internal |
| Go API + WebSocket | `backend` | `http://127.0.0.1:8080`, `ws://127.0.0.1:8081/ws` |
| Python strategy API | `strategy` | `http://127.0.0.1:8001` (container port 8000; browsers go through the backend `/strategy-api` proxy) |
| Next.js dashboard | `frontend` | `http://localhost:3001` (`FRONTEND_PORT`) |

`docker-compose.prod.yml` adds Caddy on 80/443 and serves the frontend on
`127.0.0.1:3000`; container names there are `bookfinance-<service>`.

## Configure (names only)

Copy `.env.example` to `.env` and fill values from the private secrets store
(Infisical). **Do not** commit `.env`. Full variable list:
`DOCPACK/04-runbook.md` §3.

Safety flags to check before every start: `POLY_DRY_RUN=true`,
`FUTURES_EXECUTION_MODE=paper` (or `testnet`), `DEX_ENABLED` off unless
`DEX_WALLET_ENCRYPTION_KEY` (32+ chars, separate from `ENCRYPTION_KEY`) is set;
the backend refuses to start with `DEX_ENABLED=true` and no key.

## Start (docker compose up)

```bash
# local
docker compose up -d --build
docker compose ps            # all services "running"; backend/strategy "healthy"

# production host
./deploy.sh production       # pre-flight, git pull, compose down/up, health wait
# or by hand
docker compose -f docker-compose.prod.yml up -d --build
```

Stop without losing data: `docker compose down` (named volumes `postgres_data`
and `redis_data` are kept). Never add `-v` unless the data is backed up and
meant to go.

Logs: `docker compose logs -f <service>`.

## Health check

```bash
curl -s http://127.0.0.1:8080/api/health     # backend, expect 200
curl -s http://127.0.0.1:8001/api/health     # strategy, expect 200
docker compose exec postgres pg_isready
docker compose exec redis redis-cli ping     # add -a "$REDIS_PASSWORD" if set
```

### Daily monitor (`monitor.py`)

```bash
docker compose exec strategy python /app/scripts/monitor.py
```

It reads the paper-bot state from Redis and prints positions, bankroll, PnL,
drawdown, kill-switch status and reason, per-signal PnL and one decision:

| Decision | Meaning | Action |
|---|---|---|
| `WAIT` | kill switch active, > 8 active positions, or < 10 resolved trades | Do nothing; log the state |
| `REVIEW_SIGNALS` | worst signal net PnL < -$5 | Disable it (`POLY_DISABLED_SIGNALS`), re-run |
| `ENABLE_DRY_RUN` | signal PnL acceptable | `POLY_DRY_RUN=true`, run 2-4 weeks |
| `EVALUATE` | resolved trades without PnL data | Inspect positions in Redis by hand |

Record each run in `docs/EVIDENCE_LOG.md`.

## Emergency stop

```bash
docker compose stop strategy
```

There is no Redis switch for a stop (`poly_paper:kill_override` is not read by
any code). Real grid (mainnet): `POST /strategy-api/api/real-grid/kill` (admin).
If the response has `contained: false`, read `failed` / `uncertain` and follow
`strategy/RUNBOOK.md` §Real grid kill.

## Kill-switch reset

Do **not** reset while any of these is true: active positions > 8, per-signal
PnL not reviewed, dry run shorter than 2 weeks, drawdown cause not identified
(`strategy/RUNBOOK.md` §When NOT to Reset Kill Switch).

```bash
# 1. Monitor says WAIT while the switch is active; check its numbers instead:
#    active positions <= 8 and every signal's PnL reviewed
docker compose exec strategy python /app/scripts/monitor.py

# 2. Read the kill event: rule, equity, open positions, recent trades
curl -s http://127.0.0.1:8001/api/poly-paper/performance \
  | python -m json.tool | grep -A40 '"last_event"'

# 3. Reset through the gated API on the running bot (needs AUTH_TOKEN;
#    fails closed without it; answers 409 if the paper bot is not running)
curl -s -X POST http://127.0.0.1:8001/api/poly-paper/reset-kill-switch \
  -H "Authorization: Bearer $AUTH_TOKEN"

# 4. Run the monitor again and log the reset in docs/EVIDENCE_LOG.md
docker compose exec strategy python /app/scripts/monitor.py
```

Never edit `poly_paper:state` in Redis to clear it: that skips the token, the
evidence checklist and the journal (`docs/postmortems/2026-11-29-polymarket-paper-drawdown.md`).
Each trigger and reset is appended to `data/poly_paper_journal.jsonl`
(`POLY_JOURNAL_PATH`).

Real-grid risk halt is separate and takes two explicit steps:
`POST /strategy-api/api/risk/reset` (clears the halt), then
`POST /strategy-api/api/real-grid/enable` (resumes; 409 while still halted).

## Rollback

1. Put safety on first: `POLY_DRY_RUN=true` in `.env`; leave the kill switch
   active; stop real grid with the kill endpoint if it runs.
2. Back up before touching the database:
   ```bash
   docker exec bookfinance-postgres pg_dump -U trading trading_bot | gzip > db_$(date +%F).sql.gz
   docker cp bookfinance-redis:/data/dump.rdb redis_$(date +%F).rdb
   ```
3. Check out the last good commit or tag and rebuild:
   ```bash
   git fetch --tags
   git checkout <previous-tag-or-commit>
   docker compose -f docker-compose.prod.yml up -d --build
   ```
   Do not run `./deploy.sh` for this step: it pulls `main` again.
4. Migrations: those with a `.down.sql` in `backend/migrations/` can be
   reversed; `013`, `014`, `018`, `019` and `020` have none and are one-way —
   restore the backup instead:
   ```bash
   gunzip -c db_<date>.sql.gz | docker exec -i bookfinance-postgres psql -U trading trading_bot
   ```
5. Run the health checks and `monitor.py` above; record the rollback in
   `docs/EVIDENCE_LOG.md`.

## Re-key DEX wallets (one time, owner-approved)

Before 2026-11-03 wallet keys were sealed with a constant in `wallet_service.go`,
which is public in git history. Rows sealed that way no longer open. To move
them to `DEX_WALLET_ENCRYPTION_KEY`:

1. Back up the database.
2. Dry run (changes nothing; lists legacy rows by address):
   `DATABASE_URL=... DEX_WALLET_ENCRYPTION_KEY=... go run ./cmd/rekey-dex-wallets` (from `backend/`)
3. Any listed address that holds funds was readable by anyone with the repo:
   move the funds to a fresh wallet first, then retire the old one.
4. With owner approval: run again with `-apply` (one transaction).

## Owner

Solo operator (bookchaowalit). No multi-person on-call.

## Non-claims

Not proof of production uptime. No production host is confirmed running; a
restore from backup has not been tested.
