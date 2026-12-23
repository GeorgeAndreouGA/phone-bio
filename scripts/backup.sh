#!/usr/bin/env bash
# Write a consistent copy of the biography database to the given file.
#   ./scripts/backup.sh [bio-backup.sqlite3]
# Restore:
#   docker compose down
#   docker run --rm -i --network none -v bio-website_data:/data bio-website:local \
#     sh -c 'cat > /data/bio.sqlite3' < bio-backup.sqlite3
#   docker compose up -d
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
out=${1:-bio-backup-$(date +%Y%m%d-%H%M%S).sqlite3}
docker compose exec -T web python -c '
import sqlite3, sys
source, copy = sqlite3.connect("/data/bio.sqlite3"), sqlite3.connect("/tmp/backup.sqlite3")
source.backup(copy)
copy.close()
sys.stdout.buffer.write(open("/tmp/backup.sqlite3", "rb").read())
' > "$out"
docker compose exec -T web rm -f /tmp/backup.sqlite3
echo "Saved $out"
