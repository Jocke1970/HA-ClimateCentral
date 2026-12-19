"""Lovelace reconciliation uses the HA collection API, never edits storage files."""
import unittest
from copy import deepcopy

from custom_components.climatecentral.card_resource import reconcile, CARD_URL, LEGACY_PATH


class MockCollection:
    def __init__(self, items=()):
        self.items = deepcopy(list(items))
        self.writes = []
        self.loaded = False

    async def async_get_info(self):
        self.loaded = True
        return {"resources": len(self.items)}

    def async_items(self):
        assert self.loaded
        return self.items

    async def async_create_item(self, data):
        assert self.loaded
        assert data["res_type"] == "module"
        self.writes.append(("create", data))
        self.items.append({"id": "new", "url": data["url"], "type": data["res_type"]})

    async def async_update_item(self, item_id, data):
        assert self.loaded and set(data) == {"url"}
        self.writes.append(("update", item_id, data))
        next(item for item in self.items if item["id"] == item_id).update(data)


def item(url, id="a", type="module"):
    return {"id": id, "url": url, "type": type}


class CardResources(unittest.IsolatedAsyncioTestCase):
    async def test_install_and_reloads(self):
        other = item("/local/another.js", "other")
        c = MockCollection([other])
        self.assertEqual((await reconcile(c, True))["status"], "created")
        self.assertEqual((await reconcile(c, True))["status"], "current")
        self.assertEqual(c.items, [other, item(CARD_URL, "new")])
        self.assertEqual(len(c.writes), 1)

    async def test_legacy_and_version_update(self):
        for url in (LEGACY_PATH + "?v=1", CARD_URL.split("?")[0] + "?v=old"):
            c = MockCollection([item(url)])
            self.assertEqual(await reconcile(c, True),
                             {"status": "updated", "count": 1, "previous_url": url})
            self.assertEqual(c.items, [item(CARD_URL)])
            self.assertEqual((await reconcile(c, True))["status"], "current")
            self.assertEqual(len(c.writes), 1)

    async def test_conflicts_and_yaml_never_write(self):
        for items, writable, expected in [
            ([item(LEGACY_PATH), item(CARD_URL, "b")], True, "duplicate_conflict"),
            ([item("https://example.com/climatecentral-card.js")], True, "resource_conflict"),
            ([item("/hacsfiles/old/climatecentral-card.js")], True, "resource_conflict"),
            ([item(LEGACY_PATH, type="css")], True, "resource_conflict"),
            ([item(CARD_URL)], False, "yaml_current"),
            ([item(LEGACY_PATH)], False, "yaml_manual"),
            ([], False, "yaml_manual"),
        ]:
            c = MockCollection(items)
            self.assertEqual((await reconcile(c, writable))["status"], expected)
            self.assertEqual(c.items, items)
            self.assertEqual(c.writes, [])
