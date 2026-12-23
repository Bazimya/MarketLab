#!/usr/bin/env bash
# Copy research RESULTS from the Mac to the server's dashboard (read-only there). Run from the project folder:
#     deploy/publish_results.sh root@SERVER_IP
# Sends: config/, the experiment database, reports/, and dataset manifests (provenance records).
# Never sends raw or processed market data, .env, or logs.
set -euo pipefail
target="${1:?usage: deploy/publish_results.sh root@SERVER_IP}"
cd "$(git rev-parse --show-toplevel)"
dest="/opt/marketlab/app"
items=(config)
[ -f db/marketlab.sqlite ] && items+=(db/marketlab.sqlite)
[ -d reports ] && items+=(reports)
[ -d data/manifests ] && items+=(data/manifests)
rsync -az --relative --delete-after "${items[@]}" "$target:$dest/"
ssh "$target" "chown -R root:marketlab $dest/config $dest/db $dest/reports $dest/data && chmod -R u=rwX,g=rX,o= $dest/config $dest/db $dest/reports $dest/data"
echo "Published: ${items[*]}"
