#!/usr/bin/env bash
# Deploy (or update) the MarketLab dashboard code on the server. Run from the project folder on the Mac:
#     deploy/deploy_dashboard.sh root@SERVER_IP [--allow-uncommitted]
# Copies the committed code (git archive HEAD). Never data, .env, logs or anything .gitignore excludes.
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
# Keep results and secrets that live on the server (published from the Mac, or set there).
if [ -d app ]; then
  for keep in .env db reports data config; do
    [ -e "app/$keep" ] && { rm -rf "app.new/$keep"; mv "app/$keep" "app.new/$keep"; }
  done
  rm -rf app.old && mv app app.old
fi
mv app.new app
mkdir -p app/db app/reports app/data/manifests
[ -d venv ] || python3.12 -m venv venv
venv/bin/pip install -q --upgrade pip >/dev/null
venv/bin/pip install -q -r app/requirements.txt
# Code and results: owned by root, readable by the marketlab user, never writable by it.
chown -R root:marketlab /opt/marketlab/app
chmod -R u=rwX,g=rX,o= /opt/marketlab/app
[ -f app/.env ] && chmod 640 app/.env
cp app/deploy/marketlab-dashboard.service /etc/systemd/system/marketlab-dashboard.service
systemctl daemon-reload
systemctl enable --now marketlab-dashboard >/dev/null 2>&1
systemctl restart marketlab-dashboard
for i in $(seq 1 30); do curl -fs http://172.17.0.1:8501/_stcore/health >/dev/null && break; sleep 1; done
curl -fs http://172.17.0.1:8501/_stcore/health >/dev/null && echo "dashboard running: revision $(cat app/REVISION)" || { journalctl -u marketlab-dashboard -n 30 --no-pager; exit 1; }
REMOTE
