#!/usr/bin/env bash
# ONE-TIME move of research state from this Mac to the server's workspace (/var/lib/marketlab).
#     deploy/seed_server_state.sh root@SERVER_IP
# Sends data/ (original exports, processed datasets, manifests), the experiment database and reports/.
# It REFUSES if the server already has a database, so research done online can never be overwritten.
# Never sends .env or logs.
set -euo pipefail
target="${1:?usage: deploy/seed_server_state.sh root@SERVER_IP}"
cd "$(git rev-parse --show-toplevel)"
state="/var/lib/marketlab"
if ssh "$target" "test -e $state/db/marketlab.sqlite"; then
  echo "The server already has its own experiment database; nothing was sent (it is never overwritten)."
  exit 1
fi
[ -f db/marketlab.sqlite ] || { echo "No local database to send."; exit 1; }
ssh "$target" "install -d -o marketlab -g marketlab -m 0750 $state $state/data $state/db $state/reports"
rsync -a --ignore-existing data/ "$target:$state/data/"
rsync -a --ignore-existing reports/ "$target:$state/reports/"
rsync -a --ignore-existing db/marketlab.sqlite "$target:$state/db/marketlab.sqlite"
# Owned by the app user; original exports stay read-only (raw files are never changed).
ssh "$target" "chown -R marketlab:marketlab $state && chmod -R u+rwX,g+rX,o= $state && find $state/data/raw -type f -exec chmod 0440 {} +"
echo "Seeded $state on $target: data, database and reports."
