"""The feed key: the shared secret the MT5 script sends with every message.

It is created on the dashboard (behind the dashboard password) and shown ONCE, for pasting into the MT5
script's settings. Only its SHA-256 hash is stored (live/feed_key.json), so the key can't be read back from
the server; a lost key is replaced by creating a new one, which makes the old one stop working at once.
This is not a broker credential: it only lets the script deliver prices to MarketLab.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

KEY_FILE = "feed_key.json"
KEY_BYTES = 32


def _digest(key: str) -> str:
    return hashlib.sha256(key.strip().encode("utf-8")).hexdigest()


def create_key(live_dir: Path) -> str:
    """Make a new random key, store only its hash (replacing any older key), and return the key itself."""
    live_dir = Path(live_dir)
    live_dir.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(KEY_BYTES)
    record = {"sha256": _digest(key), "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    tmp = live_dir / (KEY_FILE + ".tmp")
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(live_dir / KEY_FILE)
    return key


def key_info(live_dir: Path) -> Optional[dict]:
    """When the current key was created (never the key or its hash), or None if there is none."""
    path = Path(live_dir) / KEY_FILE
    if not path.exists():
        return None
    return {"created_at": json.loads(path.read_text(encoding="utf-8"))["created_at"]}


def check_key(live_dir: Path, offered: Optional[str]) -> bool:
    path = Path(live_dir) / KEY_FILE
    if not offered or not path.exists():
        return False
    stored = json.loads(path.read_text(encoding="utf-8"))["sha256"]
    return hmac.compare_digest(stored, _digest(offered))
