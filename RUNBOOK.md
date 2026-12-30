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

## Real money: three rules for the production host

1. **Before any stop, restart, deploy or rollback, do all of §Emergency stop**,
   whatever the flags say. `BINANCE_TH_USE_TESTNET` covers `strategy` only; the
   Go grid in `backend` trades with its own keys and does not read it. A kill
   lives in memory: a new container starts with real grid switched on again.
   The kill cancels **every** open order on its symbols, also ones you placed by
   hand. Before planned work write down the orders you want to keep. Placed again
   on those symbols while `strategy` runs, they can be cancelled again (rule 3).
2. **Every start uses the safe override**, so `strategy` always comes back
   unable to place real orders. Make it once, next to the compose file (it is
   not tracked):
   ```bash
   printf 'services:\n  strategy:\n    environment:\n      BINANCE_TH_USE_TESTNET: "true"\n      SIGNAL_ORDER_EXECUTION_ENABLED: "false"\n' > docker-compose.safe.yml
   PC="docker compose -f docker-compose.prod.yml -f docker-compose.safe.yml"
   ```
   `$PC` below means these two files. Add your own override files (for example
   for `POLY_DRY_RUN`) between them, never after the safe one.
   The first line stops the grid, DCA and trend bots, the second stops orders sent
   from strategy signals through the backend.
   Do not use `./deploy.sh production`, nor the GitHub workflow with
   `deploy_production=true` that Gate 4 of the checklist names: both recreate the
   containers with no emergency stop, no backup and no safe override, and the
   workflow then deletes unused images and volumes (`docker system prune -af
   --volumes`). Deploy by hand as in §Start.
3. **Safety mode stops new orders, not cancels.** `strategy` still reads the open
   orders of its symbols and cancels those older than 4 hours or too far from the
   price, also ones placed by hand, before or after a restart. An order you want to keep on those symbols
   needs `strategy` stopped. Taking the key out of `.env` is not enough: a running
   container keeps it, and keys saved in the database come back after a restart.

Going back to real money is a step of its own, only with the owner's approval and
the gates in `docs/READINESS_CHECKLIST.md`.

## Configure (names only)

Copy `.env.example` to `.env` and fill values from the private secrets store
(Infisical). **Do not** commit `.env`. Full variable list:
`DOCPACK/04-runbook.md` §3.

Safety flags to check before every start: `FUTURES_EXECUTION_MODE=paper` (or
`testnet`), `DEX_ENABLED` off unless `DEX_WALLET_ENCRYPTION_KEY` (32+ chars,
separate from `ENCRYPTION_KEY`) is set; the backend refuses to start with
`DEX_ENABLED=true` and no key.

Real-money Binance TH orders (real grid, DCA, trend bots) need an explicit
`BINANCE_TH_USE_TESTNET=false` in the `strategy` container; unset or `true`
keeps them in safety mode. `docker-compose.yml` passes it (default `true`);
`docker-compose.prod.yml` does not pass it, so it is unset there. Check before
every start and after every restart:

```bash
# same rule as the bots: os.getenv(..., "true").strip().lower() == "false"
if M=$(docker compose -f <compose-file> exec -T strategy python -c \
     'import os; print("MAINNET: REAL MONEY" if os.getenv("BINANCE_TH_USE_TESTNET", "true").strip().lower() == "false" else "safety mode")'); then
  echo "$M"
else
  echo "CHECK FAILED: could not read strategy env (not running?); this is not safe, check again"
fi
```

Only a successful `exec` counts: if it fails (container stopped or
restarting), the flag is unknown, not unset.

That command reads the container that runs **now**. Before a start, also check
what the next container will get from the compose files and `.env`:

```bash
if C=$(docker compose -f <compose-file> config strategy); then
  # Safe only when the flag is absent or exactly true; any other spelling counts as real money.
  if echo "$C" | grep 'BINANCE_TH_USE_TESTNET:' | grep -Evq '^ +BINANCE_TH_USE_TESTNET: "?true"?$'; then
    echo "NEXT START: MAINNET, REAL MONEY"
  else
    echo "next start: safety mode"
  fi
else
  echo "CHECK FAILED: do not start"
fi
```

Give it the same `-f` list as the start command.

The compose files do **not** pass `POLY_DRY_RUN` or `POLY_DISABLED_SIGNALS` to
the `strategy` container, so setting them in `.env` alone has no effect. Add
them to the `strategy` service `environment:` (or a compose override file),
recreate it, and check what the bot sees:

```bash
# local
docker compose up -d strategy
docker compose exec strategy env | grep '^POLY_'
# production: §Emergency stop first (this recreates the container), then
$PC up -d strategy
$PC exec strategy env | grep '^POLY_'
```

## Start (docker compose up)

```bash
# local
docker compose up -d --build
docker compose ps            # all services "running"; backend/strategy "healthy"

# production host: §Emergency stop first, then §Backup, then
git pull --ff-only origin main \
  && $PC config strategy | grep -Eq '^ +BINANCE_TH_USE_TESTNET: "?true"?$' \
  && $PC up -d --build || echo "STOPPED: pull failed, flag not true, or start failed"
$PC exec -T strategy printenv BINANCE_TH_USE_TESTNET    # must print: true
```

Stop without losing data: `docker compose down` (named volumes `postgres_data`
and `redis_data` are kept). Never add `-v` unless the data is backed up and
meant to go. Stopping or recreating a container does **not** cancel its open
orders (`strategy/infrastructure/api/app.py:511` cancels the grid task only;
`backend/cmd/main.go:608-629` stops no bot): on production run §Emergency stop
first.

Logs: `docker compose logs -f <service>`.

All `docker compose` commands below use the local file. On the production
host write `$PC` instead of `docker compose` in every one of them (stop, exec,
ps, logs); without the production file compose uses the local settings on the
same containers.

## Health check

```bash
curl -s http://127.0.0.1:8080/api/health     # backend, expect 200
# strategy answers 200 even without Redis: require both fields below
curl -s http://127.0.0.1:8001/api/health     # expect "status":"healthy","redis_connected":true
docker compose exec postgres pg_isready
# REDIS_PASSWORD must be set in this shell (from the secrets store); without it: NOAUTH
REDISCLI_AUTH="$REDIS_PASSWORD" docker compose exec -e REDISCLI_AUTH redis redis-cli ping   # expect PONG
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

The strategy API does not start the Polymarket paper bot (the start call in
`strategy/infrastructure/api/app.py` is commented out), and there is no
supported start command in this deployment yet. Setting `POLY_DRY_RUN=true`
alone runs nothing. Do not start counting a 2-4 week dry run until the paper
bot is shown running: new would-trade lines day to day in
`docker compose logs strategy` (the counter in `/api/poly-paper/performance`
stops at 200 and starts again with the process).

## Emergency stop

Kill **before** stopping any container. Stopping a container does not cancel
open orders.

1. `POST /strategy-api/api/real-grid/kill` (admin). The kill endpoint lives in
   `strategy`; it also stops the Go grid loop and cancels open orders.
   Read the response. With `contained: true`, go to step 3. With anything
   else do step 2 **at once**: the Go loop may still be placing orders. Only
   then read `failed` / `uncertain` and follow `strategy/RUNBOOK.md` §Real grid
   kill (retry after 60 s, check the exchange by hand).
2. If strategy does not answer (container down, or the proxy times out), or
   answers without `contained: true` (for example `go_bot_stopped: false`):
   stop the Go loop on the backend. This does not cancel orders. First note
   the exchange and symbol it traded (`/api/bot/status`), then stop it:
   ```bash
   curl -s -m 10 http://127.0.0.1:8080/api/bot/status -H "Authorization: Bearer $AUTH_TOKEN"; echo
   curl -s -m 10 -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8080/api/bot/stop -H "Authorization: Bearer $AUTH_TOKEN"
   ```
   Each call gives up after 10 seconds; send the stop even when the status
   does not come. Only `200` (loop stopped) or `409` (no loop running) counts as stopped.
   After any other answer the loop may still place orders: stop the container
   (`docker compose stop backend`, on production `$PC stop backend`) before
   step 4.
3. Then stop the strategy service:
   ```bash
   docker compose stop strategy     # local
   $PC stop strategy                # production
   ```
4. Always look at the exchanges yourself, also after `contained: true`: the kill
   sees only the account of the keys it has now, not one whose keys were replaced.
   The repo has no command to list or cancel orders. Use the app or website of every
   exchange that has a key configured, or had one since the last start of the
   bots (a removed key leaves its orders open), not Binance TH alone: the Go bot can
   trade another exchange and symbols outside `REAL_SYMBOLS`. List the open
   orders and fills of **all** symbols, cancel each open one the bots placed.
   An order sent just before the stop can still arrive: list them again after
   2 and after 10 minutes, and go on only when both show no bot order. Check
   every row of `bot_unresolved_orders` on the exchange as well. Record what
   you saw in `docs/EVIDENCE_LOG.md`. Do not restart real grid
   until this is done.

There is no Redis switch for a stop (`poly_paper:kill_override` is not read by
any code).

## Kill-switch reset

Reset only when Gate 2 in `docs/READINESS_CHECKLIST.md` is fully met and the
owner has approved it. The API checks the token, not these conditions. Do
**not** reset while any of these is true: active positions > 8, per-signal
PnL not reviewed, dry run shorter than 2 weeks, drawdown cause not identified
(`strategy/RUNBOOK.md` §When NOT to Reset Kill Switch).

The reset works only on a paper bot that is running and connected to Redis.
The API does not start the paper bot on its own (`strategy/infrastructure/api/app.py`
startup), so with the stock compose files the call answers `409` and nothing
is reset.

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

Dry-run days must come from before the switch fired. While it is active the
bot logs no would-trade entries (`strategy/app/polymarket/paper_bot.py:383-385`
returns before the dry-run log at lines 1006-1017). If `docs/EVIDENCE_LOG.md`
does not hold two weeks of such evidence from before the trigger, do not
reset: the owner decides.

Never edit `poly_paper:state` in Redis to clear it: that skips the token, the
evidence checklist and the journal (`docs/postmortems/2026-11-29-polymarket-paper-drawdown.md`).
Each trigger and reset is appended to `data/poly_paper_journal.jsonl`
(`POLY_JOURNAL_PATH`).

Real-grid risk halt is separate and takes two explicit steps:
`POST /strategy-api/api/risk/reset` (clears the halt), then
`POST /strategy-api/api/real-grid/enable` (resumes; 409 while still halted).

## Backup (before every deploy)

Take this **before** a deploy, so a rollback has a copy from before any new
migration ran. Names come from the container's own settings; `pipefail`
makes a failed `pg_dump` fail the whole command.

```bash
# Outside the checkout, so no `git add` can pick the files up.
mkdir -p -m 700 ~/bookfinance-backups && cd ~/bookfinance-backups
umask 077                      # the dump holds money records: only you may read it
set -o pipefail -o noclobber   # never overwrite an existing backup file
D=$(date +%F-%H%M%S)
docker exec bookfinance-postgres sh -c 'psql -At -U "$POSTGRES_USER" "$POSTGRES_DB" \
  -c "SELECT extversion FROM pg_extension WHERE extname = '"'timescaledb'"'"' > db_$D.timescaledb \
  && [ -s db_$D.timescaledb ] && echo "version ok"
docker exec bookfinance-postgres sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' \
  | gzip > db_$D.sql.gz && gunzip -t db_$D.sql.gz && echo "db backup ok"

# Redis writes to AOF; force a fresh RDB snapshot, wait for it, then copy.
# REDISCLI_AUTH is passed by name from the shell (set it from the secrets store).
export REDISCLI_AUTH="$REDIS_PASSWORD"
R="docker exec -e REDISCLI_AUTH bookfinance-redis redis-cli"
BEFORE=$($R LASTSAVE); $R BGSAVE
for i in $(seq 1 120); do [ "$($R LASTSAVE)" != "$BEFORE" ] && break; sleep 1; done
if [ "$($R LASTSAVE)" != "$BEFORE" ] \
   && $R INFO persistence | grep -q 'rdb_last_bgsave_status:ok'; then
  docker cp bookfinance-redis:/data/dump.rdb redis_$D.rdb \
    && chmod 600 redis_$D.rdb && echo "redis backup ok"   # holds session tokens
else
  echo "redis backup FAILED (no new snapshot in 120 s or save error)"
fi
```

Keep a file as a backup only when its command printed `ok`; the database backup
needs both `version ok` and `db backup ok`. Do not start or deploy without them:
the block goes on to Redis after a failed database backup, so its last line
proves nothing. Go back to the checkout afterwards.

## Rollback

All commands here are for production (`-f docker-compose.prod.yml`).

1. Safety first: do all of §Emergency stop, step 4 (looking at the exchanges
   yourself) also after `contained: true`: both loops stopped, no open bot order
   left on any exchange, and that written in `docs/EVIDENCE_LOG.md`. Leave the paper kill switch active.
   Older code reads an unset `BINANCE_TH_USE_TESTNET` as mainnet
   (before commit `0df5ec4` the default was `false`, see
   `strategy/app/real_grid_bot.py`), and the prod compose does not pass the
   variable. So step 4 sets it explicitly before any container starts.
2. Stop the services that write data:
   ```bash
   $PC stop backend strategy frontend
   ```
3. Database, only if the bad deploy ran a migration. Do this step **before**
   step 4, while the newer checkout (with its `.down.sql` files) is still in
   place. Compare the current version with the highest migration number in the
   previous release's `backend/migrations/`:
   ```bash
   docker exec bookfinance-postgres sh -c \
     'psql -U "$POSTGRES_USER" "$POSTGRES_DB" -c "SELECT version, dirty FROM schema_migrations"'
   ```
   If `dirty` is `true`, a migration stopped halfway and the schema matches
   no known version: do not use (a); use (b).
   a. `dirty` is `false` and every migration above the previous release's
      number has a `.down.sql`. Down files can delete data (`025` drops
      `bot_unresolved_orders`, `023` drops `bot_traded_symbols`, `021` drops
      `paper_trades`). So first take a fresh backup (§Backup) and keep it;
      that backup is the copy of dropped tables. Real orders also need the
      exchange: for `bot_unresolved_orders`, check each order's real status
      on the exchange and write down what is still open. `paper_trades` is
      simulated and has nothing to check on an exchange; the backup keeps
      it. Then undo them one at a time, newest first. Each run applies the
      down file and sets the version below it in one transaction (`-1` with
      `-f -`, the SQL read from stdin), so a failure changes nothing. The
      file is read first; if that fails or it is empty, nothing is sent.
      Example for `025` (version goes back to `24`):
      ```bash
      SQL=$(cat backend/migrations/025_*.down.sql) && [ -n "$SQL" ] \
      && printf '%s\nUPDATE schema_migrations SET version = 24, dirty = false;\n' "$SQL" \
      | docker exec -i bookfinance-postgres \
        sh -c 'psql -1 -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB" -f -' \
        && echo "down 025 ok"
      ```
      Repeat until the version equals the previous release's highest number;
      stop on any run that does not print `ok`.
   b. `dirty` is `true`, or any of them has no `.down.sql` (`013`, `014`,
      `018`, `019` and `020` are one-way): restore the backup taken
      **before** the bad deploy into a separate database, check it, then swap.
      The backup has no orders placed after it was taken, so real orders
      also need the exchange here: first take a fresh backup of the current
      database (§Backup) and keep it. Then take the truth from the exchange
      itself, not from the database (rows leave `bot_unresolved_orders`
      once confirmed, and old orders may have filled after the backup): list
      every open order and every fill since the before-deploy backup was
      taken on the exchange, and compare them with the orders and positions
      in the backup you are about to restore. Cancel what is still open or
      track it by hand, and write down every fill the backup does not know
      about, before trading is turned back on.
   ```bash
   umask 077
   set -o pipefail -o noclobber
   cd ~/bookfinance-backups                  # go back to the checkout for step 4
   V=$(cat db_<before-deploy>.timescaledb)   # the version the backup was made with
   gunzip -c db_<before-deploy>.sql.gz > restore_<before-deploy>.sql && echo "backup file ok" \
   && docker exec bookfinance-postgres sh -c 'createdb -T template0 -U "$POSTGRES_USER" restore_check' \
   && docker exec -e V="$V" bookfinance-postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" restore_check -c "CREATE EXTENSION timescaledb VERSION '"'\$V'"';" -c "SELECT timescaledb_pre_restore();"' \
   && docker exec -i bookfinance-postgres \
     sh -c 'psql -1 -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" restore_check -f -' \
     < restore_<before-deploy>.sql \
   && docker exec bookfinance-postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" restore_check -c "SELECT timescaledb_post_restore();"' \
   && echo "restore ok"
   ```
   The file is unpacked in full first, so `psql` never sees a cut-off dump.
   The database holds TimescaleDB hypertables, so `timescaledb_pre_restore()`
   runs before the restore and `timescaledb_post_restore()` after it, in the
   restore database (https://www.tigerdata.com/docs/deploy/self-hosted/backup-and-restore/logical-backup).
   Delete `restore_<before-deploy>.sql` afterwards (the `.gz` stays).
   `-T template0` matters: the image puts TimescaleDB in the default template, and
   `CREATE EXTENSION` would then fail.
   `createdb` must succeed: it fails if `restore_check` is left from an
   earlier try, and then nothing is restored. `restore_check` is only ever
   this temporary copy; drop the leftover inside the same container and run
   again:
   `docker exec bookfinance-postgres sh -c 'dropdb -U "$POSTGRES_USER" restore_check'`. `-1` restores in
   one transaction, so a failed restore leaves `restore_check` empty.
   Only on `backup file ok` and `restore ok`: compare row counts of the main
   tables in `restore_check`, then swap (the old database is kept). `-1` runs
   both renames in one transaction: if either fails, neither happens and the
   original database keeps its name. A rename fails while anything is still
   connected to either database, so the services must be stopped (step 2):
   ```bash
   docker exec bookfinance-postgres sh -c '
     psql -1 -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
       -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO \"${POSTGRES_DB}_bad_$(date +%Y%m%d)\"" \
       -c "ALTER DATABASE restore_check RENAME TO \"$POSTGRES_DB\""' && echo "swap ok"
   ```
   Without `swap ok` the bad database is still in use: do **not** go on to step 4.
   A TimescaleDB background worker can hold a connection to either database. Stop
   the workers in both, then run the swap again:
   ```bash
   docker exec bookfinance-postgres sh -c 'for d in "$POSTGRES_DB" restore_check; do
     psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$d" -c "SELECT _timescaledb_functions.stop_background_workers()"; done'
   ```
4. Check out the last good commit or tag and start it with the safe override
   (rule 2 at the top). `true` is safe for old and new code; unset is not safe for
   old code. Nothing starts when the flag is not there.
   A release from before commit `41a38d1` (2026-09-09) sends signal orders with no
   switch to stop it. This must print `ok`; if not, choose a newer release:
   ```bash
   git merge-base --is-ancestor 41a38d1 <previous-tag-or-commit> && echo ok
   ```
   Then:
   ```bash
   git fetch --tags && git checkout <previous-tag-or-commit> \
   && $PC config strategy | grep -Eq '^ +BINANCE_TH_USE_TESTNET: "?true"?$' \
   && $PC up -d --build \
   || echo "STOPPED: checkout failed, flag not true, or start failed"
   ```
5. Right after the restart, read the flag in the running container:
   ```bash
   $PC exec -T strategy printenv BINANCE_TH_USE_TESTNET
   ```
   It must print exactly `true`. Anything else, or nothing: do all of §Emergency
   stop again. An answer to the kill without the field `contained` (older releases
   answer only `status: killed`) confirms nothing: do its steps 2 to 4.
6. Run the health checks and `monitor.py` above with `$PC`; record the rollback in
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
