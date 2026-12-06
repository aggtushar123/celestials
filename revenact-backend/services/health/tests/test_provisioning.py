"""The scorecard a tenant that signs up *after* the deploy starts with.

`migrations/0002` covers everyone who existed when it ran, and nobody after.
This half was missing until the end-to-end flow found it: a brand-new tenant's
scores were still right — `scoring.scored_rows` falls back to the catalogue's
shipped defaults — but Settings > Health scoring opened on an empty list, and
the first thing an admin would have to do is rebuild from scratch the scorecard
the product was already using on them.
"""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APITestCase

from services.accounts.models import Organisation
from services.health import catalogue
from services.health.models import Rubric
from services.health.provisioning import ensure_default_rubric


class EnsureDefaultRubricTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        Rubric.objects.filter(organisation=self.org).delete()

    def test_it_creates_a_published_default(self):
        rubric = ensure_default_rubric(self.org)
        self.assertEqual(rubric.name, "Alfred default")
        self.assertTrue(rubric.is_default)
        self.assertEqual(rubric.status, "published")
        self.assertEqual(rubric.latest_version.number, 1)
        self.assertIsNone(rubric.latest_version.published_by)
        self.assertFalse(rubric.has_unpublished_changes())

    def test_it_holds_todays_components(self):
        rubric = ensure_default_rubric(self.org)
        self.assertEqual(
            [(row.key, row.weight, row.settings) for row in rubric.components.all()],
            [
                (key, weight, settings)
                for key, weight, settings in catalogue.seed_components(catalogue.ORGANIZATION)
            ],
        )
        self.assertEqual(sum(row.weight for row in rubric.components.all()), Decimal("10.0"))

    def test_the_frozen_copy_carries_its_labels(self):
        rubric = ensure_default_rubric(self.org)
        frozen = rubric.latest_version.components.all()
        self.assertEqual(
            [row.label for row in frozen],
            [
                "Customer Touch",
                "AI Pulse",
                "Licence Utilization",
                "Aggregate Adoption Score",
                "Support Tickets Volume",
            ],
        )

    def test_it_is_idempotent(self):
        first = ensure_default_rubric(self.org)
        second = ensure_default_rubric(self.org)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Rubric.objects.filter(organisation=self.org).count(), 1)

    def test_a_tenant_that_edited_theirs_keeps_it(self):
        mine = Rubric.objects.create(
            organisation=self.org,
            name="House rules",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
            band_good_min=Decimal("8.0"),
            band_average_min=Decimal("5.0"),
        )
        self.assertEqual(ensure_default_rubric(self.org).pk, mine.pk)
        mine.refresh_from_db()
        self.assertEqual(mine.name, "House rules")

    def test_an_archived_default_does_not_count_as_having_one(self):
        gone = Rubric.objects.create(
            organisation=self.org,
            name="Old",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
            is_archived=True,
        )
        fresh = ensure_default_rubric(self.org)
        self.assertNotEqual(fresh.pk, gone.pk)
        self.assertFalse(fresh.is_archived)

    def test_it_matches_what_the_seeding_migration_produces(self):
        # A tenant that signed up yesterday and one that signed up today have
        # to be scored by the same scorecard, or "no score moves" holds for
        # half the population.
        from importlib import import_module

        migration = import_module("services.health.migrations.0002_seed_default_rubrics")

        rubric = ensure_default_rubric(self.org)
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
        self.assertEqual(rubric.band_good_min, Decimal(migration.BAND_GOOD_MIN))
        self.assertEqual(rubric.band_average_min, Decimal(migration.BAND_AVERAGE_MIN))


class SignupProvisioningTests(APITestCase):
    """The one place a new tenant is made, so the one place this hooks in."""

    def signup(self, name="Acme Inc", email="alice@acme.io"):
        response = self.client.post(
            "/api/v1/auth/signup/",
            {
                "organisation_name": name,
                "name": "Alice Admin",
                "email": email,
                "password": "supersecret1",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["access"]

    def test_a_new_tenant_has_a_scorecard_before_it_has_a_customer(self):
        token = self.signup()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        body = self.client.get("/api/v1/health/rubrics/?applies_to=organization").data
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["results"][0]["name"], "Alfred default")
        self.assertEqual(body["results"][0]["status"], "published")

    def test_and_a_draft_account_scorecard_nothing_is_scored_by_yet(self):
        token = self.signup()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        body = self.client.get("/api/v1/health/rubrics/?applies_to=account").data
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["results"][0]["name"], "Alfred default")
        self.assertEqual(body["results"][0]["status"], "draft")

    def test_it_is_ready_to_edit_rather_than_empty(self):
        token = self.signup()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        rubric_id = self.client.get("/api/v1/health/rubrics/?applies_to=organization").data[
            "results"
        ][0]["id"]
        detail = self.client.get(f"/api/v1/health/rubrics/{rubric_id}/").data
        self.assertEqual(len(detail["components"]), 5)
        self.assertEqual(sum(row["share"] for row in detail["components"]), 100.0)

    def test_each_tenant_gets_its_own(self):
        self.signup("Acme Inc", "alice@acme.io")
        self.signup("Globex", "gus@globex.io")
        # One default per record type per tenant.
        self.assertEqual(Rubric.objects.filter(name="Alfred default", is_archived=False).count(), 4)
        self.assertEqual(
            Organisation.objects.count() * 2,
            Rubric.objects.filter(segment__isnull=True, is_archived=False).count(),
        )
