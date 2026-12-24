#!/usr/bin/env bash
# Daily backup of the server's research workspace (/var/lib/marketlab). Run by marketlab-backup.timer as root.
#
# Each backup is one file, /var/backups/marketlab/marketlab-<UTC time>.tar.gz, holding:
#   db/marketlab.sqlite   a consistent snapshot (SQLite backup API, safe while the app is running)
#   data/                 original exports (read-only), processed datasets, manifests, import history
#   reports/              every report and trade list
#   live/live.sqlite      a consistent snapshot of the live prices received from MT5 (if any), and
#   live/feed_key.json    the feed key's hash (never the key), so a restore keeps the MT5 script working
# plus a .sha256 file. A backup is checked before it is kept: the snapshot must pass SQLite's integrity
# check, and the archive must list cleanly. A failed backup leaves no file behind and the service fails
# (visible in `systemctl status marketlab-backup`). Backups older than KEEP_DAYS are removed, but the
# newest KEEP_MIN are always kept, so pruning can never delete the last good backups.
set -euo pipefail
STATE="${MARKETLAB_STATE:-/var/lib/marketlab}"
DEST="${MARKETLAB_BACKUP_DIR:-/var/backups/marketlab}"
KEEP_DAYS="${KEEP_DAYS:-30}"
KEEP_MIN="${KEEP_MIN:-7}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
name="marketlab-$stamp.tar.gz"

install -d -m 0700 "$DEST"
work="$(mktemp -d "$DEST/.work-XXXXXX")"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/db"
if [ -f "$STATE/db/marketlab.sqlite" ]; then
  python3 - "$STATE/db/marketlab.sqlite" "$work/db/marketlab.sqlite" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
rows = dst.execute("SELECT count(*) FROM experiments").fetchone()[0]
dst.close(); src.close()
if ok != "ok":
    sys.exit(f"database snapshot failed the integrity check: {ok}")
print(f"database snapshot ok: {rows} experiments")
PY
fi

mkdir -p "$work/live"
if [ -f "$STATE/live/live.sqlite" ]; then
  python3 - "$STATE/live/live.sqlite" "$work/live/live.sqlite" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
rows = dst.execute("SELECT count(*) FROM bars").fetchone()[0]
dst.close(); src.close()
if ok != "ok":
    sys.exit(f"live database snapshot failed the integrity check: {ok}")
print(f"live snapshot ok: {rows} bars")
PY
fi
[ -f "$STATE/live/feed_key.json" ] && cp -p "$STATE/live/feed_key.json" "$work/live/"

tar -czf "$work/$name" -C "$work" db live -C "$STATE" --exclude='selftest-*' data reports
tar -tzf "$work/$name" >/dev/null
(cd "$work" && sha256sum "$name" > "$name.sha256")
mv "$work/$name.sha256" "$DEST/"
mv "$work/$name" "$DEST/"
chmod 0600 "$DEST/$name" "$DEST/$name.sha256"
echo "backup written: $DEST/$name ($(du -h "$DEST/$name" | cut -f1))"

# Prune: older than KEEP_DAYS, never touching the newest KEEP_MIN.
mapfile -t all < <(ls -1t "$DEST"/marketlab-*.tar.gz 2>/dev/null)
for old in "${all[@]:$KEEP_MIN}"; do
  if [ -n "$(find "$old" -mtime +"$KEEP_DAYS")" ]; then
    rm -f "$old" "$old.sha256"
    echo "removed old backup: $(basename "$old")"
  fi
done
