#!/usr/bin/env bash
set -euo pipefail
umask 077
root="$(cd "$(dirname "$0")/.." && pwd)"
output="${1:?Usage: bash scripts/backup.sh /existing/backup-directory}"
[ -d "$output" ] || { printf '%s\n' 'Backup directory must already exist' >&2; exit 1; }
file="$output/workbench-$(date -u +%Y%m%dT%H%M%SZ).dump"
[ ! -e "$file" ] || { printf '%s\n' 'Refusing to overwrite an existing backup' >&2; exit 1; }
(cd "$root" && docker compose exec -T db pg_dump -U workbench -d workbench -Fc) > "$file.partial"
(cd "$root" && docker compose exec -T db pg_restore --list) < "$file.partial" > /dev/null
mv "$file.partial" "$file"
printf 'Backup created: %s\n' "$file"
