"""Reconcile the bundled Lovelace resource without editing dashboard contents."""
import logging
from urllib.parse import urlsplit

from .const import CARD_URL

_LOGGER = logging.getLogger(__name__)
CARD_PATH = CARD_URL.split("?", 1)[0]
LEGACY_PATH = "/local/lyfco_12k_duo/climatecentral-card.js"
KNOWN_PATHS = (CARD_PATH, LEGACY_PATH)


def resource_kind(url):
    """Recognize exact local URLs; other same-name modules require review."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.scheme and not parts.netloc and parts.path in KNOWN_PATHS:
        return "managed"
    if parts.path.rstrip("/").rsplit("/", 1)[-1].lower() == "climatecentral-card.js":
        return "other"
    return None


async def reconcile(resources, writable):
    """Use HA's resource collection methods, preserving existing IDs."""
    await resources.async_get_info()  # Ensure lazy storage collection is loaded.
    candidates = [(item, resource_kind(item.get("url"))) for item in resources.async_items()]
    candidates = [(item, kind) for item, kind in candidates if kind]
    urls = [item["url"] for item, _ in candidates]
    if len(candidates) > 1:
        return {"status": "duplicate_conflict", "count": len(candidates)}
    if not writable:
        return {"status": "yaml_current" if len(urls) == 1 and urls[0] == CARD_URL
                and candidates[0][0].get("type") == "module" else "yaml_manual",
                "count": len(candidates)}
    if candidates:
        item, kind = candidates[0]
        if kind != "managed" or item.get("type") != "module" or not item.get("id"):
            return {"status": "resource_conflict", "count": 1}
        if item["url"] == CARD_URL:
            return {"status": "current", "count": 1}
        previous = item["url"]
        await resources.async_update_item(item["id"], {"url": CARD_URL})
        return {"status": "updated", "count": 1, "previous_url": previous}
    await resources.async_create_item({"url": CARD_URL, "res_type": "module"})
    return {"status": "created", "count": 1}


async def async_sync_card(hass):
    """Optional Lovelace support. A resource failure must not stop telemetry."""
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA
        from homeassistant.components.lovelace.resources import ResourceStorageCollection
        data = hass.data.get(LOVELACE_DATA)
        if data is None:
            return {"status": "lovelace_unavailable"}
        resources = data.resources
        return await reconcile(resources, isinstance(resources, ResourceStorageCollection))
    except Exception:
        _LOGGER.warning("ClimateCentral could not reconcile the Lovelace resource; "
                        "check dashboard resources and reload the integration", exc_info=True)
        return {"status": "error"}
