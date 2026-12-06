"""Unit tier: what a conversation remembers of the items it looked up."""

from django.test import SimpleTestCase

from services.a2a.agent import _items_in, _system


class ItemsTests(SimpleTestCase):
    def test_items_are_found_wherever_a_result_names_them(self):
        found = {}
        _items_in(
            {"waiting": 2, "items": [{"ref": "bundle:1", "title": "Logins", "customer": "Acme"}]},
            found,
        )
        _items_in({"ran": {"sent_to": "Ann"}, "ref": "bundle:2", "title": "Renewal"}, found)
        _items_in({"needs_confirmation": True, "ref": "bundle:1"}, found)
        _items_in({"error": "no"}, found)
        self.assertEqual(found, {"bundle:1": ("Logins", "Acme"), "bundle:2": ("Renewal", "")})

    def test_the_model_is_told_the_refs_only_when_there_are_some(self):
        self.assertNotIn("ref |", _system("Carl", {}))
        told = _system("Carl", {"bundle:1": ("Logins", "Acme")})
        self.assertIn("bundle:1 | Logins | Acme", told)
        self.assertIn("answering Carl", told)
