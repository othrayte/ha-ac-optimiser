"""Download recorder history + schedules from a Home Assistant instance (read-only).

Usage:
    HA_URL=http://homeassistant.local:8123 HA_TOKEN_FILE=~/.ha_token \
        python tools/fetch_history.py data/replay.local.json data/

The replay config (shape: tools/replay.example.json) lists which entities to fetch.
Only GET endpoints and the read-only schedule.get_schedule action are used.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta


def _req(url: str, token: str, body: dict | None = None) -> object:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.load(resp)


def main() -> None:
    cfg_path, out_dir = sys.argv[1], sys.argv[2]
    with open(cfg_path) as f:
        cfg = json.load(f)
    base = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
    with open(os.path.expanduser(os.environ["HA_TOKEN_FILE"])) as f:
        token = f.read().strip()
    days = float(os.environ.get("DAYS", "12"))
    os.makedirs(out_dir, exist_ok=True)

    now = datetime.now(UTC)
    start = (now - timedelta(days=days)).isoformat()
    end = urllib.parse.quote(now.isoformat())
    attr_entities = set(cfg.get("attribute_entities", []))
    plain_entities = set(cfg.get("plain_entities", [])) - attr_entities
    for name, ents, extra in (("attrs", attr_entities, ""), ("plain", plain_entities, "&minimal_response&no_attributes")):
        if not ents:
            continue
        url = f"{base}/api/history/period/{urllib.parse.quote(start)}?end_time={end}&filter_entity_id={','.join(sorted(ents))}{extra}"
        data = _req(url, token)
        with open(os.path.join(out_dir, f"{name}.json"), "w") as fh:
            json.dump(data, fh)
        print(f"{name}: {len(data)} entities")

    schedules = [z["schedule"] for z in cfg["zones"] if z.get("schedule")]
    if schedules:
        resp = _req(f"{base}/api/services/schedule/get_schedule?return_response", token, {"entity_id": schedules})
        with open(os.path.join(out_dir, "schedules.json"), "w") as fh:
            json.dump(resp.get("service_response", resp), fh)
        print(f"schedules: {len(schedules)}")


if __name__ == "__main__":
    main()
