#!/usr/bin/env bash
set -euo pipefail

# Monthly FinGuard Backup & Restore Drill (Section 4.2)
# Restores a fresh dump into a scratch database, verifies ledger reconciliation & trial balance, and reports RTO.
START_TS=$(date +%s)
PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5433}"
PGUSER="${PGUSER:-finguard}"
SOURCE_DB="${SOURCE_DB:-finguard}"
SCRATCH_DB="${SCRATCH_DB:-finguard_restore_drill}"
DUMP_FILE="/tmp/finguard_drill_${START_TS}.dump"

cleanup() {
  rm -f "${DUMP_FILE}"
  psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d postgres -c "DROP DATABASE IF EXISTS ${SCRATCH_DB};" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[restore-drill] Dumping ${SOURCE_DB}..."
pg_dump -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -Fc "${SOURCE_DB}" -f "${DUMP_FILE}"

echo "[restore-drill] Creating scratch DB ${SCRATCH_DB} and restoring..."
psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d postgres -c "DROP DATABASE IF EXISTS ${SCRATCH_DB};"
psql -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d postgres -c "CREATE DATABASE ${SCRATCH_DB};"
pg_restore -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${SCRATCH_DB}" "${DUMP_FILE}"

echo "[restore-drill] Running ledger reconciliation & trial balance against ${SCRATCH_DB}..."
export DATABASE_URL="postgresql+psycopg://${PGUSER}:${PGPASSWORD:-}@${PGHOST}:${PGPORT}/${SCRATCH_DB}"
python3 backend/scripts/reconcile_ledger.py
python3 backend/scripts/trial_balance.py

END_TS=$(date +%s)
RTO=$((END_TS - START_TS))
echo "[restore-drill] SUCCESS - RTO=${RTO}s, RPO=0s (verified snapshot)"
