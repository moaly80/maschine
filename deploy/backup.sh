#!/bin/sh
set -eu
umask 077
target=${1:?Usage: deploy/backup.sh /secure/backup/directory}
mkdir -p "$target"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
tmp=$(mktemp -d "$target/.mp-$stamp.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
docker compose exec -T db pg_dump -Fc --no-owner -U mp_schema maschine > "$tmp/database.dump"
docker compose exec -T web tar -C /data -czf - receipts > "$tmp/receipts.tar.gz"
test -s "$tmp/database.dump"
tar -tzf "$tmp/receipts.tar.gz" >/dev/null
( cd "$tmp" && sha256sum database.dump receipts.tar.gz > SHA256SUMS )
mv "$tmp" "$target/$stamp"
trap - EXIT HUP INT TERM
printf '%s\n' "$target/$stamp"
