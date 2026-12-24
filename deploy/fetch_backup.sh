#!/usr/bin/env bash
# Copy the newest server backup to this Mac (an off-server copy, in case the server itself is lost).
#     deploy/fetch_backup.sh root@SERVER_IP [destination folder, default: ~/MarketLab-backups]
# The checksum is verified after the copy.
set -euo pipefail
target="${1:?usage: deploy/fetch_backup.sh root@SERVER_IP [folder]}"
dest="${2:-$HOME/MarketLab-backups}"
latest="$(ssh "$target" 'ls -1t /var/backups/marketlab/marketlab-*.tar.gz | head -1')"
[ -n "$latest" ] || { echo "No backup on the server yet."; exit 1; }
mkdir -p "$dest"
rsync -a "$target:$latest" "$target:$latest.sha256" "$dest/"
(cd "$dest" && shasum -a 256 -c "$(basename "$latest").sha256")
echo "Copied $(basename "$latest") to $dest"
