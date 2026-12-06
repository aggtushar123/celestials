"""Account scorecards (delivery 2): a computed score introduced where there was none.

The claims, in the order they matter:

* **nothing moves until somebody publishes** (HR-11). With only a draft, or no
  Account scorecard at all, every stored `Account.health_score` stands — on
  write, nightly, and on read — because there is no shipped default for an
  Account to fall back on;
* publishing re-scores the tenant's Accounts and nothing else: not its
  Organizations, not another tenant's Accounts, not an overridden Account;
* resolution, preview and the nightly job reach an Account's tenant through
  its Organizations, since an Account has no organisation of its own;
* a page of Accounts resolves in a bounded number of queries;
* the nightly job records each Account's month-end, stamped with the version
  that scored it once one does.
"""

from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from services.accounts.models import Organisation, User
from services.customers.management.commands.run_health_maintenance import (
    last_completed_month_end,
)
from services.customers.models import Account, Customer, HealthSnapshot
from services.health import catalogue
from services.health.models import Rubric, RubricComponent
from services.health.preview import preview
from services.health.publish import publish
from services.health.scoring import RESOLVED_ATTR, attach_versions
from services.segments.models import Segment
from services.segments.tests.fixtures import rule


class AccountFixture(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        cls.org.ensure_system_roles()
        cls.admin = User.objects.create_user(
            email="alice@acme.io",
            password="supersecret1",
            name="Alice Admin",
            organisation=cls.org,
            role=User.Role.ADMIN,
        )
        cls.csm = User.objects.create_user(
            email="carl@acme.io",
            password="supersecret1",
            name="Carl CSM",
            organisation=cls.org,
            role=User.Role.CSM,
        )
        cls.pizza = Customer.objects.create(
            organisation=cls.org, name="Pizza Hut", owner=cls.admin, health_score=Decimal("5.0")
        )
        cls.other_org = Organisation.objects.create(name="Globex", currency="USD")
        cls.globex_customer = Customer.objects.create(
            organisation=cls.other_org, name="Globex Corp", health_score=Decimal("5.0")
        )

    def setUp(self):
        self.client.force_authenticate(self.admin)

    def account(self, name, *, pulse=None, score="5.0", parent=None, **extra):
        account = Account.objects.create(
            name=name,
            owner=extra.pop("owner", self.admin),
            health_score=Decimal(score),
            ai_pulse_value=pulse,
            **extra,
        )
        account.customers.add(parent or self.pizza)
        return account

    def rubric(self, name="Alfred default", *, components=(("ai_pulse", "2.0"),), **extra):
        extra.setdefault("applies_to", Rubric.AppliesTo.ACCOUNT)
        rubric = Rubric.objects.create(organisation=self.org, name=name, **extra)
        for position, (key, weight) in enumerate(components):
            RubricComponent.objects.create(
                rubric=rubric, key=key, weight=Decimal(weight), position=position
            )
        return rubric

    def go(self, rubric):
        return publish(rubric, actor=self.admin, today=self.today)

    def scores(self, *records):
        return [type(r).objects.get(pk=r.pk).health_score for r in records]


class NothingMovesUntilPublishedTests(AccountFixture):
    def test_a_draft_scores_nothing(self):
        emea = self.account("Pizza EMEA", pulse=5, score="3.0")
        self.rubric()  # a draft: never published
        emea.recalculate_health()
        self.assertEqual(self.scores(emea), [Decimal("3.0")])

    def test_the_nightly_job_leaves_stored_scores_alone(self):
        emea = self.account("Pizza EMEA", pulse=5, score="3.0")
        self.rubric()
        out = StringIO()
        call_command("recalculate_health", "--org-email", self.admin.email, stdout=out)
        self.assertEqual(self.scores(emea), [Decimal("3.0")])
        self.assertIn("accounts: changed 0", out.getvalue())

    def test_the_detail_payload_names_no_scorecard_and_breaks_nothing_down(self):
        emea = self.account("Pizza EMEA", pulse=5)
        response = self.client.get(f"/api/v1/accounts/{emea.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["health_breakdown"], [])
        self.assertIsNone(response.data["health_rubric"])
        self.assertEqual(response.data["health_score"], "5.0")


class PublishTests(AccountFixture):
    def test_publishing_scores_the_tenants_accounts(self):
        high = self.account("Pizza EMEA", pulse=5)
        middling = self.account("Pizza West", pulse=3)
        _version, recomputed, kept, _moved = self.go(self.rubric())
        self.assertEqual(self.scores(high, middling), [Decimal("10.0"), Decimal("5.0")])
        self.assertEqual((recomputed, kept), (1, 0))  # 5.0 was already 5.0

    def test_organizations_and_other_tenants_are_untouched(self):
        self.account("Pizza EMEA", pulse=5)
        elsewhere = Account.objects.create(name="Globex EU", ai_pulse_value=5)
        elsewhere.customers.add(self.globex_customer)
        self.go(self.rubric())
        self.assertEqual(self.scores(self.pizza, elsewhere), [Decimal("5.0"), Decimal("5.0")])

    def test_an_override_survives(self):
        pinned = self.account(
            "Pizza EMEA", pulse=5, score="2.0", health_score_override=Decimal("2.0")
        )
        _version, _recomputed, kept, _moved = self.go(self.rubric())
        self.assertEqual(self.scores(pinned), [Decimal("2.0")])
        self.assertEqual(kept, 1)

    def test_a_segment_scorecard_outranks_the_default(self):
        emea = self.account("Pizza EMEA", pulse=5)
        west = self.account("Pizza West", pulse=5)
        self.go(self.rubric())
        # A segment holding exactly EMEA, by pin, so the rules are not the
        # thing under test (the same arrangement test_resolve.py uses).
        segment = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="EMEA",
            kind=Segment.Kind.ACCOUNT,
            rules=rule("health_score", "gt", 100),
            pinned_ids=[emea.pk],
        )
        special = self.rubric(
            "EMEA", components=(("csm_pulse", "1.0"),), segment=segment, priority=5
        )
        Account.objects.filter(pk=emea.pk).update(csm_pulse_score=1)
        self.go(special)
        self.assertEqual(self.scores(emea, west), [Decimal("0.0"), Decimal("10.0")])


class PreviewTests(AccountFixture):
    def test_the_draft_default_shows_every_stored_score_moving(self):
        self.account("Pizza EMEA", pulse=5, score="5.0")
        self.account("Pizza West", pulse=1, score="5.0")
        self.account("Pizza Pinned", pulse=5, health_score_override=Decimal("4.0"))
        result = preview(self.rubric(), today=self.today, viewer=self.admin)
        self.assertEqual(result["moved"], {"up": 1, "down": 1, "unchanged": 0})
        self.assertEqual(result["overridden_excluded"], 1)
        self.assertEqual(
            {row["name"]: row["after"] for row in result["movers"]},
            {"Pizza EMEA": "10.0", "Pizza West": "0.0"},
        )

    def test_movers_the_caller_cannot_open_are_counted_not_named(self):
        hidden_owner = User.objects.create_user(
            email="dana@acme.io",
            password="supersecret1",
            name="Dana",
            organisation=self.org,
            role=User.Role.CSM,
        )
        private = Customer.objects.create(
            organisation=self.org, name="Private Co", owner=hidden_owner
        )
        self.account("Private EMEA", pulse=5, parent=private, owner=hidden_owner)
        result = preview(self.rubric(), today=self.today, viewer=self.csm)
        self.assertEqual(result["moved"]["up"], 1)
        self.assertEqual(result["movers"], [])
        self.assertEqual(result["movers_hidden"], 1)

    def test_preview_writes_nothing(self):
        emea = self.account("Pizza EMEA", pulse=5, score="5.0")
        preview(self.rubric(), today=self.today, viewer=self.admin)
        self.assertEqual(self.scores(emea), [Decimal("5.0")])


class NightlyTests(AccountFixture):
    def test_published_scorecards_keep_accounts_current(self):
        emea = self.account("Pizza EMEA", pulse=5)
        self.go(self.rubric())
        Account.objects.filter(pk=emea.pk).update(ai_pulse_value=1)
        call_command("recalculate_health", "--org-email", self.admin.email, stdout=StringIO())
        self.assertEqual(self.scores(emea), [Decimal("0.0")])

    def test_dry_run_writes_nothing(self):
        emea = self.account("Pizza EMEA", pulse=5)
        self.go(self.rubric())
        Account.objects.filter(pk=emea.pk).update(ai_pulse_value=1)
        out = StringIO()
        call_command("recalculate_health", "--org-email", self.admin.email, "--dry-run", stdout=out)
        self.assertEqual(self.scores(emea), [Decimal("10.0")])
        self.assertIn("Pizza EMEA: 10.0 -> 0.0", out.getvalue())


class AccountApiTests(AccountFixture):
    def test_writing_a_score_pins_it(self):
        emea = self.account("Pizza EMEA", pulse=5)
        self.go(self.rubric())
        response = self.client.patch(
            f"/api/v1/accounts/{emea.pk}/", {"health_score": "3.5"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["health_score"], "3.5")
        self.assertTrue(response.data["health_score_is_overridden"])
        self.assertIsNone(response.data["health_rubric"])  # a human's number, not a scorecard's

    def test_clearing_the_pin_hands_the_score_back_to_the_scorecard(self):
        emea = self.account("Pizza EMEA", pulse=5, health_score_override=Decimal("3.5"))
        version, *_ = self.go(self.rubric())
        response = self.client.patch(
            f"/api/v1/accounts/{emea.pk}/", {"health_score": None}, format="json"
        )
        self.assertEqual(response.data["health_score"], "10.0")
        self.assertFalse(response.data["health_score_is_overridden"])
        self.assertEqual(
            response.data["health_rubric"],
            {"id": version.rubric_id, "name": "Alfred default", "version": 1},
        )
        self.assertEqual(
            [(row["key"], row["points"]) for row in response.data["health_breakdown"]],
            # Points are out of the component's weight; only the headline is
            # rescaled to 10.
            [("ai_pulse", "2.0")],
        )

    def test_an_unrelated_edit_does_not_pin_anything(self):
        emea = self.account("Pizza EMEA", pulse=5, score="3.0")
        response = self.client.patch(
            f"/api/v1/accounts/{emea.pk}/", {"name": "Pizza Europe"}, format="json"
        )
        self.assertFalse(response.data["health_score_is_overridden"])
        self.assertEqual(response.data["health_score"], "3.0")

    def test_a_new_account_is_scored_once_it_belongs_to_a_tenant(self):
        self.go(self.rubric())
        response = self.client.post(
            f"/api/v1/customers/{self.pizza.pk}/accounts/",
            {"name": "Pizza APAC", "ai_pulse_value": 5},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Account.objects.get(name="Pizza APAC").health_score, Decimal("10.0"))

    def test_the_list_carries_no_breakdown(self):
        # Detail only: resolving per row on an unpaginated list is the cost
        # AccountDetailSerializer exists to avoid.
        self.account("Pizza EMEA", pulse=5)
        response = self.client.get(f"/api/v1/customers/{self.pizza.pk}/accounts/")
        self.assertNotIn("health_breakdown", response.data[0])
        self.assertIn("health_score_is_overridden", response.data[0])

    def test_an_account_scorecard_rejects_an_organization_only_component(self):
        rubric = self.rubric()
        response = self.client.put(
            f"/api/v1/health/rubrics/{rubric.pk}/components/",
            {"components": [{"key": "licence_utilization", "weight": "1.0"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)


class InputsTests(AccountFixture):
    def test_an_untouched_account_is_measured_from_its_creation(self):
        emea = self.account("Pizza EMEA")
        self.assertEqual(emea.health_inputs(today=self.today)["days_since_touch"], 0)

    def test_inputs_an_account_cannot_have_are_absent(self):
        inputs = self.account("Pizza EMEA").health_inputs(today=self.today)
        for name in ("active_seats", "contracted_seats", "ces_percentage", "primary_product"):
            self.assertNotIn(name, inputs)

    def test_a_page_resolves_in_bounded_queries(self):
        self.go(self.rubric())
        few = [self.account(f"Few {n}") for n in range(2)]
        many = [self.account(f"Many {n}") for n in range(10)]

        def cost(rows):
            fresh = list(Account.objects.filter(pk__in=[row.pk for row in rows]))
            with CaptureQueriesContext(connection) as queries:
                attach_versions(fresh, today=self.today, record_type=catalogue.ACCOUNT)
            self.assertTrue(all(getattr(row, RESOLVED_ATTR) is not None for row in fresh))
            return len(queries)

        self.assertEqual(cost(few), cost(many))


class AccountHistoryTests(AccountFixture):
    """The nightly job starts an Account's history. Snapshots are never
    backfilled (HR-7), so every month it did not capture is a month lost."""

    def maintain(self, *args):
        out = StringIO()
        call_command("run_health_maintenance", "--org-email", self.admin.email, *args, stdout=out)
        return out.getvalue()

    def snapshot(self, account):
        return HealthSnapshot.objects.get(account=account)

    def test_records_the_stored_score_unstamped_before_anything_is_published(self):
        emea = self.account("Pizza EMEA", pulse=5, score="3.0", csm_pulse_score=4)
        self.rubric()  # a draft: never published

        output = self.maintain()

        snapshot = self.snapshot(emea)
        self.assertEqual(snapshot.captured_on, last_completed_month_end())
        self.assertEqual(snapshot.health_score, Decimal("3.0"))
        self.assertEqual((snapshot.csm_pulse_score, snapshot.ai_pulse_value), (4, 5))
        self.assertIsNone(snapshot.rubric_version)
        self.assertIn("recorded 1 account snapshot(s)", output)

    def test_stamps_the_published_version_that_scored_it(self):
        emea = self.account("Pizza EMEA", pulse=5, score="3.0")
        version = self.go(self.rubric())[0]

        self.maintain()

        emea.refresh_from_db()
        snapshot = self.snapshot(emea)
        self.assertEqual(snapshot.rubric_version, version)
        self.assertEqual(snapshot.health_score, emea.health_score)
        self.assertNotEqual(snapshot.health_score, Decimal("3.0"))

    def test_an_account_under_two_organizations_is_recorded_once(self):
        emea = self.account("Pizza EMEA")
        sister = Customer.objects.create(organisation=self.org, name="Pizza Express")
        emea.customers.add(sister)

        self.maintain()
        self.maintain()

        self.assertEqual(HealthSnapshot.objects.filter(account=emea).count(), 1)

    def test_leaves_a_month_already_recorded_and_other_tenants_alone(self):
        emea = self.account("Pizza EMEA", score="3.0")
        theirs = self.account("Globex EU", parent=self.globex_customer)
        HealthSnapshot.objects.create(
            account=emea, captured_on=last_completed_month_end(), health_score="1.0"
        )

        output = self.maintain()

        self.assertEqual(self.snapshot(emea).health_score, Decimal("1.0"))
        self.assertFalse(HealthSnapshot.objects.filter(account=theirs).exists())
        self.assertIn("1 account(s) already had one", output)

    def test_dry_run_records_nothing(self):
        self.account("Pizza EMEA")
        output = self.maintain("--dry-run")
        self.assertFalse(HealthSnapshot.objects.filter(account__isnull=False).exists())
        self.assertIn("would record 1 account snapshot(s)", output)
