"""The draft Account default (`migrations/0004`), and why it is a draft.

Two layers, mirroring `test_seed_gate.py` for the Organization default:

* the migration's frozen table still equals `catalogue.seed_components(ACCOUNT)`,
  so a tenant seeded on deploy and one created at signup start from the same
  scorecard;
* the migration really writes that table, for every tenant, **as a draft** —
  which is the whole of HR-11 for Accounts: nothing resolves to a draft, so no
  stored Account score moves until somebody previews and publishes.
"""

from decimal import Decimal
from importlib import import_module

from django.test import SimpleTestCase, TestCase

from services.accounts.models import Organisation
from services.health import catalogue
from services.health.models import Rubric, RubricVersion
from services.health.provisioning import ensure_default_rubric

migration = import_module("services.health.migrations.0004_seed_account_default_drafts")


class FrozenAccountTableMatchesCatalogueTests(SimpleTestCase):
    def test_the_keys_weights_and_settings_all_match(self):
        frozen = [
            (key, Decimal(weight), settings) for key, weight, settings in migration.COMPONENTS
        ]
        live = [
            (key, Decimal(weight), settings)
            for key, weight, settings in catalogue.seed_components(catalogue.ACCOUNT)
        ]
        self.assertEqual(frozen, live)

    def test_every_frozen_key_can_score_an_account(self):
        for key, _weight, _settings in migration.COMPONENTS:
            with self.subTest(key=key):
                entry = catalogue.entry_for(key)
                self.assertIsNotNone(entry, f"{key} was retired without updating the seed")
                self.assertTrue(entry.available)
                self.assertTrue(entry.applies(catalogue.ACCOUNT))

    def test_the_organization_default_did_not_move(self):
        # The Account default is its own list; the Organization one is the
        # rubric that existed before scorecards did and must stay put (HR-11).
        self.assertEqual(
            [key for key, _w, _s in catalogue.seed_components(catalogue.ORGANIZATION)],
            ["customer_touch", "ai_pulse", "licence_utilization", "adoption", "support_tickets"],
        )


class AccountSeedMigrationTests(TestCase):
    def setUp(self):
        Rubric.objects.filter(applies_to=catalogue.ACCOUNT).delete()
        self.acme = Organisation.objects.create(name="Acme Inc", currency="USD")
        self.globex = Organisation.objects.create(name="Globex", currency="USD")

    def seed(self):
        from django.apps import apps as live_apps

        migration.seed(live_apps, None)

    def account_default(self, organisation):
        return Rubric.objects.get(
            organisation=organisation, applies_to=catalogue.ACCOUNT, segment__isnull=True
        )

    def test_every_tenant_gets_one(self):
        self.seed()
        for organisation in (self.acme, self.globex):
            with self.subTest(tenant=organisation.name):
                rubric = self.account_default(organisation)
                self.assertEqual(rubric.name, "Revenact default")
                self.assertTrue(rubric.is_default)

    def test_it_is_left_a_draft_so_nothing_moves_on_deploy(self):
        self.seed()
        rubric = self.account_default(self.acme)
        self.assertEqual(rubric.status, "draft")
        self.assertFalse(RubricVersion.objects.filter(rubric=rubric).exists())

    def test_its_components_are_the_frozen_table(self):
        self.seed()
        rubric = self.account_default(self.acme)
        self.assertEqual(
            [
                (row.key, row.weight, row.settings, row.when_missing)
                for row in rubric.components.all()
            ],
            [
                (key, Decimal(weight), settings, "exclude")
                for key, weight, settings in migration.COMPONENTS
            ],
        )

    def test_running_it_twice_does_not_make_a_second_default(self):
        self.seed()
        self.seed()
        self.assertEqual(
            Rubric.objects.filter(organisation=self.acme, applies_to=catalogue.ACCOUNT).count(), 1
        )

    def test_a_tenant_that_already_built_its_own_is_left_alone(self):
        mine = Rubric.objects.create(
            organisation=self.acme, name="House rules", applies_to=catalogue.ACCOUNT
        )
        self.seed()
        self.assertEqual(self.account_default(self.acme), mine)

    def test_it_reverses_but_keeps_a_published_one(self):
        from django.apps import apps as live_apps

        self.seed()
        kept = self.account_default(self.acme)
        RubricVersion.objects.create(
            rubric=kept,
            number=1,
            band_good_min=kept.band_good_min,
            band_average_min=kept.band_average_min,
        )
        migration.unseed(live_apps, None)
        self.assertTrue(Rubric.objects.filter(pk=kept.pk).exists())
        self.assertFalse(
            Rubric.objects.filter(organisation=self.globex, applies_to=catalogue.ACCOUNT).exists()
        )


class ProvisioningTests(TestCase):
    """Signup's half: the same draft, built from the live catalogue."""

    def setUp(self):
        self.acme = Organisation.objects.create(name="Acme Inc", currency="USD")
        Rubric.objects.filter(organisation=self.acme).delete()

    def test_the_account_default_is_a_draft_and_the_organization_one_is_not(self):
        accounts = ensure_default_rubric(self.acme, applies_to=catalogue.ACCOUNT)
        organizations = ensure_default_rubric(self.acme)
        self.assertEqual(accounts.status, "draft")
        self.assertEqual(organizations.status, "published")
        self.assertEqual(
            [row.key for row in accounts.components.all()],
            [key for key, _w, _s in catalogue.seed_components(catalogue.ACCOUNT)],
        )

    def test_it_is_idempotent(self):
        first = ensure_default_rubric(self.acme, applies_to=catalogue.ACCOUNT)
        self.assertEqual(ensure_default_rubric(self.acme, applies_to=catalogue.ACCOUNT), first)
