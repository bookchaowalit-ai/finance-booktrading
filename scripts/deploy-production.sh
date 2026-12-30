#!/usr/bin/env bash
# Starts a new release on the production host. Called by `./deploy.sh production`
# and by the manual deploy job. It only does the last step of RUNBOOK.md (§Start):
# the emergency stop and the backup come first, by hand, and it refuses without them.
set -euo pipefail

stop() { echo "STOPPED: $1. See RUNBOOK.md §Start (production host)." >&2; exit 1; }

# In a function, so `git pull` may replace this file while it runs.
main() {
  cd "$(dirname "${BASH_SOURCE[0]}")/.."
  local running all project newest safe="docker-compose.safe.yml"
  local -a pc=(docker compose -f docker-compose.prod.yml -f "$safe")

  [ -f .env ] || stop ".env is missing"
  [ -f "$safe" ] || stop "$safe is missing"
  if grep -q "your-domain.com" Caddyfile; then stop "Caddyfile still has the placeholder domain"; fi

  running=$(docker ps --format '{{.Names}}') || stop "docker does not answer"
  if grep -Eqx 'bookfinance-(strategy|backend)' <<<"$running"; then
    stop "strategy or backend is still running: do all of §Emergency stop first"
  fi

  # A host that already has a database needs a backup made in the last two hours.
  all=$(docker volume ls --format '{{.Name}}') || stop "docker does not answer"
  project=$("${pc[@]}" config | sed -n 's/^name: *//p') || stop "the compose files are not valid"
  [ -n "$project" ] || stop "the compose project has no name"
  if grep -Fqx "${project}_postgres_data" <<<"$all"; then
    newest=$(find "$HOME/bookfinance-backups" -name 'db_*.sql.gz' -mmin -120 2>/dev/null | sort | tail -n 1 || true)
    [ -n "$newest" ] || stop "no database backup from the last 2 hours in ~/bookfinance-backups"
    gunzip -t "$newest" || stop "$newest is damaged"
    # pg_dump writes this line last: without it the dump stopped halfway.
    gunzip -c "$newest" | tail -n 10 | grep -q "PostgreSQL database dump complete" \
      || stop "$newest is not a complete dump"
    [ -s "${newest%.sql.gz}.timescaledb" ] || stop "$newest has no TimescaleDB version file beside it"
  fi

  git pull --ff-only origin main || stop "git pull failed"
  "${pc[@]}" config strategy | grep -Eq '^ +BINANCE_TH_USE_TESTNET: "?true"?$' \
    || stop "BINANCE_TH_USE_TESTNET is not true for strategy"
  "${pc[@]}" config strategy | grep -Eq '^ +SIGNAL_ORDER_EXECUTION_ENABLED: "?false"?$' \
    || stop "SIGNAL_ORDER_EXECUTION_ENABLED is not false for strategy"
  "${pc[@]}" up -d --build --wait --wait-timeout 300 \
    || { "${pc[@]}" ps -a; stop "not every service came up"; }
  "${pc[@]}" ps
  echo "Started in safety mode. Unused images and volumes were left alone."
}

main "$@"
exit
