#!/usr/bin/env bash
# Deploy (or update) the MarketLab dashboard code on the server. Run from the project folder on the Mac:
#     deploy/deploy_dashboard.sh root@SERVER_IP [--allow-uncommitted]
# Copies the committed code and settings (git archive HEAD). Never data, .env, logs or anything .gitignore excludes.
# --allow-uncommitted sends the current files instead (still only files git tracks or would track).
set -euo pipefail
target="${1:?usage: deploy/deploy_dashboard.sh root@SERVER_IP [--allow-uncommitted]}"
mode="${2:-}"
cd "$(git rev-parse --show-toplevel)"
rev="$(git rev-parse --short HEAD)"
if [ -n "$(git status --porcelain)" ]; then
  [ "$mode" = "--allow-uncommitted" ] || { echo "Commit your changes first (or pass --allow-uncommitted)."; exit 1; }
  rev="$rev-uncommitted"
fi
echo "Deploying commit $rev to $target"

ssh "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
command -v python3.12 >/dev/null
dpkg -s python3.12-venv >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3.12-venv >/dev/null
id marketlab >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /var/lib/marketlab --shell /usr/sbin/nologin marketlab
mkdir -p /opt/marketlab/app.new
rm -rf /opt/marketlab/app.new/*
REMOTE

if [ "$mode" = "--allow-uncommitted" ]; then
  git ls-files -z --cached --others --exclude-standard | while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done \
    | COPYFILE_DISABLE=1 tar --no-mac-metadata --no-xattrs --null -T - -cf - | ssh "$target" "tar -x -C /opt/marketlab/app.new && echo $rev > /opt/marketlab/app.new/REVISION"
else
  git archive --format=tar HEAD | ssh "$target" "tar -x -C /opt/marketlab/app.new && echo $rev > /opt/marketlab/app.new/REVISION"
fi

ssh "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /opt/marketlab
# Keep the password setting that lives only on the server. Settings (config/) come from the commit.
# Research data, the database and reports live in /var/lib/marketlab and are never touched by a deploy.
if [ -d app ]; then
  [ -e app/.env ] && mv app/.env app.new/.env
  rm -rf app.old && mv app app.old
fi
mv app.new app
install -d -o marketlab -g marketlab -m 0750 /var/lib/marketlab /var/lib/marketlab/data /var/lib/marketlab/db /var/lib/marketlab/reports /var/lib/marketlab/live /var/lib/marketlab/logs
[ -d venv ] || python3.12 -m venv venv
venv/bin/pip install -q --upgrade pip >/dev/null
venv/bin/pip install -q -r app/requirements.txt
# Code and settings: owned by root, readable by the marketlab user, never writable by it.
chown -R root:marketlab /opt/marketlab/app
chmod -R u=rwX,g=rX,o= /opt/marketlab/app
[ -f app/.env ] && chmod 640 app/.env
cp app/deploy/marketlab-dashboard.service app/deploy/marketlab-feed.service /etc/systemd/system/
cp app/deploy/marketlab-backup.service app/deploy/marketlab-opportunities.service app/deploy/marketlab-research.service \
   app/deploy/marketlab-alerts.service /etc/systemd/system/
# Timers: their times come from config/schedule.yaml (marketlab/scheduling.py). Rendered first, then installed.
timers=$(mktemp -d); trap 'rm -rf "$timers"' EXIT
(cd app && ../venv/bin/python -m marketlab --config-dir config render-timers --templates deploy --out "$timers")
for t in "$timers"/*.timer; do systemd-analyze calendar "$(sed -n 's/^OnCalendar=//p' "$t")" >/dev/null; done
cp "$timers"/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now marketlab-backup.timer >/dev/null 2>&1
systemctl enable --now marketlab-opportunities.timer >/dev/null 2>&1
systemctl enable --now marketlab-research.timer >/dev/null 2>&1
systemctl enable --now marketlab-alerts.timer >/dev/null 2>&1
systemctl enable --now marketlab-dashboard >/dev/null 2>&1
systemctl enable --now marketlab-feed >/dev/null 2>&1
systemctl restart marketlab-dashboard marketlab-feed
for i in $(seq 1 30); do curl -fs http://172.17.0.1:8501/_stcore/health >/dev/null && break; sleep 1; done
curl -fs http://172.17.0.1:8501/_stcore/health >/dev/null && echo "dashboard running: revision $(cat app/REVISION)" || { journalctl -u marketlab-dashboard -n 30 --no-pager; exit 1; }
for i in $(seq 1 15); do curl -fs http://172.17.0.1:8502/feed/v1/health >/dev/null && break; sleep 1; done
curl -fs http://172.17.0.1:8502/feed/v1/health >/dev/null && echo "feed receiver running" || { journalctl -u marketlab-feed -n 30 --no-pager; exit 1; }
systemctl start marketlab-opportunities.service && echo "opportunity scan: $(journalctl -u marketlab-opportunities -n 8 -o cat --no-pager | grep -E "UTC:|nothing to scan" | tail -1)" || { journalctl -u marketlab-opportunities -n 30 --no-pager; exit 1; }
REMOTE
