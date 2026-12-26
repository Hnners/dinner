"""Talking to Home Assistant through the Supervisor proxy (homeassistant_api: true)."""
import logging
import os

import httpx

log = logging.getLogger("dinner.ha")

TOKEN = os.environ.get("SUPERVISOR_TOKEN") or os.environ.get("HA_TOKEN")
BASE = os.environ.get("HA_URL", "http://supervisor/core").rstrip("/") + "/api"


def available():
    return bool(TOKEN)


async def set_state(entity_id, state, attributes):
    if not available():
        return
    try:
        async with httpx.AsyncClient(base_url=BASE, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=15) as c:
            r = await c.post(f"/states/{entity_id}", json={"state": state, "attributes": attributes})
            if r.status_code >= 400:
                log.warning("set_state %s -> %s %s", entity_id, r.status_code, r.text[:200])
    except httpx.HTTPError as e:
        log.warning("set_state %s failed: %s", entity_id, e)
