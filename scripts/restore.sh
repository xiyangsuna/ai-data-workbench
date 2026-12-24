#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
file="${1:?Usage: bash scripts/restore.sh backup.dump new_test_database --confirm-new-database}"
database="${2:?Provide a NEW test database name}"
[ "${3:-}" = '--confirm-new-database' ] || { printf '%s\n' 'Explicit confirmation is required' >&2; exit 1; }
[[ "$database" =~ ^restore_[a-z0-9_]+$ ]] || { printf '%s\n' 'Target must be a new restore_ prefixed database' >&2; exit 1; }
[ -f "$file" ] || { printf '%s\n' 'Backup file not found' >&2; exit 1; }
(cd "$root" && docker compose exec -T db createdb -U workbench "$database")
(cd "$root" && docker compose exec -T db pg_restore --exit-on-error --single-transaction -U workbench -d "$database") < "$file"
printf 'Restored into isolated database %s; the workbench database was not overwritten\n' "$database"
