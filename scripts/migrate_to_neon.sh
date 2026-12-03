#!/usr/bin/env bash
# Copy the AegisFleet database from Render (or any Postgres) into Neon.
#
#   SOURCE_DATABASE_URL='postgresql://...@dpg-xxx.oregon-postgres.render.com/aegis' \
#   NEON_DATABASE_URL='postgresql://...@ep-xxx-pooler....neon.tech/neondb?sslmode=require' \
#   ./scripts/migrate_to_neon.sh
#
# Optional:
#   DUMP_FILE=backups/before-neon.dump   where to keep the dump (default: timestamped)
#   RESTORE_INTO_NONEMPTY=1              allow restoring into a DB that already has tables
#   SKIP_DUMP=1                          reuse DUMP_FILE instead of dumping again
set -euo pipefail

: "${SOURCE_DATABASE_URL:?set SOURCE_DATABASE_URL (Render -> aegisfleet-db -> Connect -> External)}"
: "${NEON_DATABASE_URL:?set NEON_DATABASE_URL (Neon dashboard -> Connect -> pooled connection string)}"

# DDL/restore should not go through PgBouncer; the app uses the pooled URL, but
# here we swap "-pooler." out to get Neon's direct endpoint. Override explicitly
# with NEON_DIRECT_DATABASE_URL if your string uses a different host layout.
NEON_RESTORE_URL="${NEON_DIRECT_DATABASE_URL:-$(printf '%s' "$NEON_DATABASE_URL" | sed -E 's/-pooler\././')}"

TABLES=(events ledger approvals budgets agent_runs invoices shipments settings plans)

case "$NEON_DATABASE_URL" in
  *neon.tech*) ;;
  *)
    if [ "${ALLOW_NON_NEON:-0}" != "1" ]; then
      echo "Refusing: NEON_DATABASE_URL is not a neon.tech host. Set ALLOW_NON_NEON=1 to override." >&2
      exit 1
    fi
    ;;
esac

STAMP="$(date +%Y%m%d-%H%M%S)"
DUMP_FILE="${DUMP_FILE:-backups/aegisfleet-${STAMP}.dump}"
mkdir -p "$(dirname "$DUMP_FILE")"

echo "==> Source: ${SOURCE_DATABASE_URL%%\?*}" | sed -E 's#//[^@]+@#//***@#'
echo "==> Target: ${NEON_RESTORE_URL%%\?*}" | sed -E 's#//[^@]+@#//***@#'

EXISTING="$(psql "$NEON_RESTORE_URL" -Atqc \
  "select count(*) from information_schema.tables where table_schema = 'public'")"
if [ "$EXISTING" != "0" ] && [ "${RESTORE_INTO_NONEMPTY:-0}" != "1" ]; then
  echo "Refusing: target already has $EXISTING public tables. Use a fresh Neon database," >&2
  echo "or set RESTORE_INTO_NONEMPTY=1 if you really mean to overwrite." >&2
  exit 1
fi

if [ "${SKIP_DUMP:-0}" != "1" ]; then
  echo "==> Dumping to $DUMP_FILE"
  pg_dump "$SOURCE_DATABASE_URL" \
    --format=custom --no-owner --no-privileges --no-comments \
    --file="$DUMP_FILE"
fi

echo "==> Restoring into Neon"
pg_restore \
  --dbname="$NEON_RESTORE_URL" \
  --no-owner --no-privileges --no-comments \
  --exit-on-error \
  "$DUMP_FILE"

echo "==> Verifying row counts (source -> neon)"
failed=0
for t in "${TABLES[@]}"; do
  src="$(psql "$SOURCE_DATABASE_URL" -Atqc "select count(*) from public.$t")"
  dst="$(psql "$NEON_RESTORE_URL" -Atqc "select count(*) from public.$t")"
  printf '  %-12s %10s -> %10s\n' "$t" "$src" "$dst"
  [ "$src" = "$dst" ] || failed=1
done

if [ "$failed" != "0" ]; then
  echo "!! Row counts differ. Do not cut over yet; inspect the restore." >&2
  exit 1
fi

echo
echo "OK. Next:"
echo "  1. Render -> aegisfleet -> Environment -> DATABASE_URL = the Neon *pooled* URL"
echo "  2. Deploy, then check https://aegisfleet.solvor.co.in/healthz"
echo "  3. Keep this dump ($DUMP_FILE) and the Render DB until the app is verified."
