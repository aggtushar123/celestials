"""Integration tier: health modules through the scorecard endpoints and the
scorer (live health spec, delivery 3). A workspace is offered the modules of
the connectors it has connected; a module is saved as a component with its
definition, refused when it is not one; publishing freezes it; and it scores
a record from that record's own signals in a bounded number of queries."""

from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from services.connectors.models import Connector
from services.customers.models import Customer
from services.health import rollups
from services.health.models import RubricComponent, Signal
from services.health.scoring import attach_versions
from services.health.tests.test_views import RubricAPIFixture

CATALOGUE = "/api/v1/health/catalogue/"
TICKETS = {
    "name": "Jira: tickets opened",
    "source": "jira",
    "kind": "ticket",
    "measure": "count",
    "window_days": 30,
    "bad_at": 10,
    "good_at": 0,
}


class ModuleFixture(RubricAPIFixture):
    def connect(self, provider="jira", status=Connector.Status.CONNECTED):
        return Connector.objects.create(
            organisation=self.org, provider=provider, department="cs", name=provider, status=status
        )

    def components_url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/components/"

    def put(self, rubric, *rows):
        return self.client.put(self.components_url(rubric), {"components": list(rows)}, "json")

    def module(self, key="signal:jira_ticket_volume", weight="2.0", **settings):
        return {"key": key, "weight": weight, "settings": {**TICKETS, **settings}}

    def ticket_signals(self, customer, count, *, source="jira", days_ago=1):
        for _ in range(count):
            Signal.objects.create(
                organisation=self.org,
                customer=customer,
                source=source,
                kind="ticket",
                record_model="ticket",
                record_id=Signal.objects.count() + 1,
                occurred_at=timezone.now() - timedelta(days=days_ago),
            )
        # Signals made by hand skip the write path that rolls them up.
        rollups.rebuild(customer_ids=[customer.pk])


class CataloguePayloadTests(ModuleFixture):
    def test_it_offers_the_closed_choices_and_their_limits(self):
        offered = self.client.get(CATALOGUE).data["modules"]
        self.assertEqual((offered["key_prefix"], offered["horizon_days"]), ("signal:", 365))
        self.assertEqual(
            [m["value"] for m in offered["measures"]],
            ["count", "flagged", "avg_sentiment", "days_since_last"],
        )
        self.assertEqual(
            offered["measures"][2],
            {
                "value": "avg_sentiment",
                "label": "Average sentiment",
                "unit": "from -1 to 1",
                "min": -1,
                "max": 1,
            },
        )
        self.assertIn({"value": "ticket", "label": "Tickets"}, offered["kinds"])
        self.assertIn({"value": "p1_ticket", "label": "Open critical ticket"}, offered["flags"])

    def test_a_connector_module_is_usable_once_its_connector_is_connected(self):
        def jira():
            offered = self.client.get(CATALOGUE).data["modules"]
            [preset] = [p for p in offered["presets"] if p["key"] == "signal:jira_ticket_volume"]
            [source] = [s for s in offered["sources"] if s["value"] == "jira"]
            return preset, source

        preset, source = jira()
        self.assertEqual(
            (preset["available"], preset["unavailable_reason"], source["connected"]),
            (False, "Connect Jira first", False),
        )
        self.assertEqual(preset["settings"], TICKETS)

        self.connect("jira", Connector.Status.ERROR)  # connected once, not now
        self.assertFalse(jira()[0]["available"])
        Connector.objects.update(status=Connector.Status.CONNECTED)
        preset, source = jira()
        self.assertEqual((preset["available"], preset["unavailable_reason"]), (True, ""))
        self.assertTrue(source["connected"])

    def test_a_mail_module_asks_for_a_mailbox_not_a_list_of_providers(self):
        offered = self.client.get(CATALOGUE).data["modules"]
        [mail] = [p for p in offered["presets"] if p["key"] == "signal:email_recency"]
        self.assertEqual(mail["unavailable_reason"], "Connect a mailbox first")

    def test_another_workspaces_connector_offers_nothing_here(self):
        Connector.objects.create(
            organisation=self.other_org,
            provider="jira",
            department="cs",
            name="jira",
            status=Connector.Status.CONNECTED,
        )
        offered = self.client.get(CATALOGUE).data["modules"]
        self.assertFalse(any(p["available"] for p in offered["presets"]))

    def test_a_csm_may_read_it(self):
        self.as_csm()
        self.assertIn("presets", self.client.get(CATALOGUE).data["modules"])


class SaveTests(ModuleFixture):
    def test_a_module_is_saved_as_a_component_with_its_definition(self):
        self.connect()
        rubric = self.make_rubric()
        response = self.put(
            rubric, {"key": "ai_pulse", "weight": "2.0"}, self.module(name="  Jira   load ")
        )
        self.assertEqual(response.status_code, 200, response.data)
        saved = RubricComponent.objects.get(rubric=rubric, key="signal:jira_ticket_volume")
        self.assertEqual(saved.settings, {**TICKETS, "name": "Jira load"})
        [row] = [r for r in response.data["components"] if r["key"].startswith("signal:")]
        self.assertEqual((row["label"], row["share"]), ("Jira load", 50.0))

    def test_a_workspaces_own_module_takes_any_free_key(self):
        rubric = self.make_rubric()
        own = self.module("signal:c_renewal_chatter", source="", name="Renewal chatter")
        self.assertEqual(self.put(rubric, own).status_code, 200)
        twice = self.put(rubric, own, own)
        self.assertEqual(twice.status_code, 400)

    def test_a_bad_definition_or_key_is_refused_with_its_sentence(self):
        self.connect()
        rubric = self.make_rubric()
        for row, message in (
            (self.module(measure="sum"), "Choose what to measure from the list."),
            (self.module(bad_at=0), "The two values must differ"),
            (self.module(formula="x"), "A module has no setting named formula."),
            (self.module("signal:Has Spaces"), "A module's key is signal:"),
        ):
            response = self.put(rubric, row)
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn(message, str(response.data))
        self.assertFalse(RubricComponent.objects.exists())

    def test_a_source_must_be_connected_to_be_measured(self):
        rubric = self.make_rubric()
        response = self.put(rubric, self.module())
        self.assertEqual(response.status_code, 400)
        self.assertIn("Connect Jira before measuring it.", str(response.data))

    def test_a_module_already_there_survives_its_connector_being_disconnected(self):
        connector = self.connect()
        rubric = self.make_rubric()
        self.assertEqual(self.put(rubric, self.module()).status_code, 200)
        connector.delete()
        # The scorecard stays editable; the module itself is unchanged.
        again = self.put(rubric, {"key": "ai_pulse", "weight": "1.0"}, self.module())
        self.assertEqual(again.status_code, 200, again.data)
        moved = self.put(rubric, self.module(source="zendesk"))
        self.assertEqual(moved.status_code, 400)

    def test_a_csm_cannot_add_one(self):
        rubric = self.make_rubric()
        self.as_csm()
        self.assertEqual(self.put(rubric, self.module(source="")).status_code, 403)


class ScoringTests(ModuleFixture):
    def setUp(self):
        super().setUp()
        self.connect()
        self.rubric = self.make_rubric()
        self.put(self.rubric, self.module())
        self.busy = Customer.objects.create(organisation=self.org, name="Busy Co", owner=self.admin)
        self.calm = Customer.objects.create(organisation=self.org, name="Calm Co", owner=self.admin)
        self.none = Customer.objects.create(organisation=self.org, name="None Co", owner=self.admin)
        self.ticket_signals(self.busy, 8)
        self.ticket_signals(self.calm, 1)
        self.ticket_signals(self.calm, 5, days_ago=45)  # outside the window

    def publish_now(self, note=""):
        response = self.client.post(
            f"/api/v1/health/rubrics/{self.rubric.pk}/publish/", {"note": note}, "json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def score(self, customer):
        customer.refresh_from_db()
        return customer.health_score

    def test_the_preview_counts_what_the_module_would_move(self):
        response = self.client.post(f"/api/v1/health/rubrics/{self.rubric.pk}/preview/", {}, "json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["scored"], response.data["unscorable"]), (2, 1))

    def test_publishing_scores_each_record_from_its_own_signals(self):
        stored = self.score(self.none)
        self.publish_now()
        # 8 of 10 tickets is 0.2; 1 of 10 is 0.9; the only component, so out of 10.
        self.assertEqual(self.score(self.busy), Decimal("2.0"))
        self.assertEqual(self.score(self.calm), Decimal("9.0"))
        # Nothing from Jira on None Co: unmeasurable, so its score stands.
        self.assertEqual(self.score(self.none), stored)

    def test_the_version_freezes_the_modules_name_and_definition(self):
        self.publish_now()
        self.put(self.rubric, self.module(name="Renamed", bad_at=100))
        frozen = self.rubric.versions.get().components.get()
        self.assertEqual((frozen.label, frozen.settings), (TICKETS["name"], TICKETS))
        row = self.client.get(f"/api/v1/customers/{self.busy.pk}/").data
        self.assertEqual(
            [(c["key"], c["label"]) for c in row["health_breakdown"]],
            [("signal:jira_ticket_volume", "Jira: tickets opened")],
        )
        self.assertEqual(row["health_score"], "2.0")

    def test_the_nightly_rescore_and_the_health_tick_read_it_too(self):
        from services.health import live

        self.publish_now()
        self.ticket_signals(self.calm, 4)
        live.mark_dirty(customer_ids=[self.calm.pk])
        live.refresh_dirty()
        self.assertEqual(self.score(self.calm), Decimal("5.0"))  # 5 of 10

    def test_when_missing_decides_what_no_signal_means(self):
        self.put(self.rubric, {**self.module(), "when_missing": "neutral"})
        self.publish_now()
        self.assertEqual(self.score(self.none), Decimal("5.0"))

    def test_a_list_page_loads_every_rows_signals_in_one_query(self):
        self.publish_now()

        def cost(customers):
            rows = list(Customer.objects.filter(pk__in=[c.pk for c in customers]))
            with CaptureQueriesContext(connection) as queries:
                attach_versions(rows, today=timezone.localdate())
                for row in rows:
                    self.assertEqual(len(row.health_breakdown), 1)
            return len(queries)

        self.assertEqual(cost([self.busy]), cost([self.busy, self.calm, self.none]))

    def test_a_scorecard_without_modules_loads_no_signals(self):
        self.put(self.rubric, {"key": "ai_pulse", "weight": "1.0"})
        self.publish_now()
        rows = list(Customer.objects.filter(organisation=self.org))
        with CaptureQueriesContext(connection) as queries:
            attach_versions(rows, today=timezone.localdate())
            [row.health_breakdown for row in rows]
        self.assertFalse([q for q in queries if "health_dailyrollup" in q["sql"]])

    def test_an_accounts_module_reads_the_accounts_own_signals(self):
        from services.customers.models import Account
        from services.health.models import Rubric

        account = Account.objects.create(name="Busy EMEA", owner=self.admin)
        account.customers.add(self.calm)
        for _ in range(5):
            Signal.objects.create(
                organisation=self.org,
                account=account,
                source="jira",
                kind="ticket",
                record_model="ticket",
                record_id=Signal.objects.count() + 1,
                occurred_at=timezone.now(),
            )
        rollups.rebuild(account_ids=[account.pk])
        self.rubric = self.make_rubric("Accounts", applies_to=Rubric.AppliesTo.ACCOUNT)
        self.put(self.rubric, self.module())
        self.publish_now()
        account.refresh_from_db()
        # Its own five tickets, not Calm Co's one.
        self.assertEqual(account.health_score, Decimal("5.0"))
