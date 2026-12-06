"""Integration tier: a ticket source tells us something changed, and a
company's own system posts any signal (live health spec, delivery 4).

The push is a wake-up: a verified call runs the connector's ordinary sync and
reads nothing from the body. Its secret is shown once. Bursts collapse, the
poll stays as the safety net, and an inbound signal becomes a text-free
`health.Signal` on the record its customer's email names."""

import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.utils import timezone

from core.models import AuditEvent
from services.connectors import push
from services.connectors.models import Connector
from services.connectors.tests.test_tickets import FakeProvider, Fixture, remote
from services.customers.models import Ticket
from services.health.models import DirtyRecord, Signal


class PushFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.zendesk.status = Connector.Status.CONNECTED
        self.zendesk.save(update_fields=["status"])
        self.url = f"/api/v1/connectors/{self.zendesk.pk}/push/"
        self.secret_url = f"/api/v1/connectors/{self.zendesk.pk}/push-secret/"

    def enable(self):
        return push.enable(self.zendesk)

    def call(self, token=None, body=b"{}", **headers):
        if token is not None:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        with patch("services.connectors.sync.get_provider", return_value=FakeProvider()):
            return self.client.post(self.url, body, content_type="application/json", **headers)

    def fresh(self):
        self.zendesk.refresh_from_db()
        return self.zendesk


class PushSecretTests(PushFixture):
    def test_an_admin_turns_it_on_and_sees_the_secret_once(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(self.secret_url)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["url"].endswith(self.url))
        token = response.data["token"]
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(
            response.data["push"], {"supported": True, "enabled": True, "last_push_at": None}
        )
        self.assertEqual(self.fresh().get_credentials()["push_token"], token)
        # Its API credentials are untouched, and no read ever returns the secret.
        self.assertEqual(self.zendesk.get_credentials()["api_token"], "t")
        row = self.client.get(f"/api/v1/connectors/{self.zendesk.pk}/").data
        self.assertNotIn(token, json.dumps(row, default=str))
        event = AuditEvent.objects.get(action="connector.push_enabled")
        self.assertEqual(event.metadata, {"replaced": False})
        self.assertNotIn(token, json.dumps(event.metadata))

    def test_asking_again_replaces_the_secret(self):
        self.client.force_authenticate(self.admin)
        first = self.client.post(self.secret_url).data["token"]
        second = self.client.post(self.secret_url).data["token"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.call(first).status_code, 404)
        self.assertEqual(self.call(second).status_code, 200)

    def test_turning_it_off_forgets_the_secret(self):
        token = self.enable()
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.delete(self.secret_url).status_code, 204)
        self.assertFalse(self.fresh().push_enabled)
        self.assertNotIn("push_token", self.zendesk.get_credentials())
        self.assertEqual(self.call(token).status_code, 404)
        self.assertTrue(AuditEvent.objects.filter(action="connector.push_disabled").exists())

    def test_only_someone_who_manages_integrations_may(self):
        self.client.force_authenticate(self.csm)
        self.assertEqual(self.client.post(self.secret_url).status_code, 403)
        self.assertEqual(self.client.delete(self.secret_url).status_code, 403)
        self.assertFalse(self.fresh().push_enabled)

    def test_a_source_that_cannot_push_or_is_not_connected_is_refused(self):
        self.client.force_authenticate(self.admin)
        webhook = Connector.objects.create(organisation=self.org, provider="webhook", name="Form")
        webhook.set_credentials({"token": "x"})
        webhook.save()
        refused = self.client.post(f"/api/v1/connectors/{webhook.pk}/push-secret/")
        self.assertEqual(refused.status_code, 400)
        bare = Connector.objects.create(organisation=self.org, provider="jira", name="Jira")
        refused = self.client.post(f"/api/v1/connectors/{bare.pk}/push-secret/")
        self.assertEqual(
            (refused.status_code, refused.data["detail"]), (400, "Connect this source first.")
        )


class PushTests(PushFixture):
    def test_a_verified_push_syncs_the_source_at_once(self):
        token = self.enable()
        FakeProvider.queued = [remote()]
        response = self.call(token, body=b'{"anything": "a vendor sends"}')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data, {"synced": True, "created": 1, "updated": 0, "unmatched": 0}
        )
        self.assertEqual(Ticket.objects.get().customer, self.pizza)
        connector = self.fresh()
        self.assertIsNotNone(connector.last_push_at)
        self.assertIsNone(connector.sync_requested_at)
        self.assertEqual(connector.sync_cursor, "cursor-2")

    def test_the_body_is_never_read(self):
        token = self.enable()
        response = self.call(token, body=b"not json at all \xff")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Ticket.objects.exists())

    def test_no_secret_a_wrong_one_or_an_unknown_connector_is_a_404(self):
        self.enable()
        FakeProvider.queued = [remote()]
        self.assertEqual(self.call().status_code, 404)
        self.assertEqual(self.call("wrong").status_code, 404)
        self.assertFalse(Ticket.objects.exists())
        self.assertIsNone(self.fresh().last_push_at)
        self.assertEqual(AuditEvent.objects.filter(action="connector.push_rejected").count(), 2)
        self.url = "/api/v1/connectors/999999/push/"
        self.assertEqual(self.call("wrong").status_code, 404)

    def test_a_source_with_push_off_or_disabled_is_a_404_even_with_its_old_secret(self):
        self.assertEqual(self.call("anything").status_code, 404)  # never turned on
        token = self.enable()
        Connector.objects.filter(pk=self.zendesk.pk).update(is_enabled=False)
        self.assertEqual(self.call(token).status_code, 404)

    def test_the_api_token_is_not_the_push_secret(self):
        self.enable()
        self.assertEqual(self.call("t").status_code, 404)

    def test_a_push_during_a_sync_leaves_a_note_and_returns(self):
        token = self.enable()
        with patch.object(push, "_try_lock", return_value=False):
            response = self.call(token)
        self.assertEqual((response.status_code, response.data), (202, {"synced": False}))
        self.assertIsNotNone(self.fresh().sync_requested_at)

    def test_the_running_sync_goes_round_once_more_for_it(self):
        token = self.enable()
        passes = []

        def provider_pass(config, creds, cursor):
            passes.append(cursor)
            if len(passes) == 1:  # another push lands while this pass runs
                Connector.objects.filter(pk=self.zendesk.pk).update(
                    sync_requested_at=timezone.now()
                )
            return [remote(external_id=str(len(passes)), number=f"ZD-{len(passes)}")], "c", creds

        with patch.object(FakeProvider, "fetch_tickets", side_effect=provider_pass):
            response = self.call(token)
        self.assertEqual((len(passes), response.data["created"]), (2, 2))
        self.assertIsNone(self.fresh().sync_requested_at)

    def test_a_provider_failure_marks_the_connector_and_still_answers(self):
        from services.connectors.providers.base import ProviderError

        token = self.enable()
        FakeProvider.fail = ProviderError("401 from acme.zendesk.com", reauth=True)
        response = self.call(token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fresh().status, Connector.Status.ERROR)


class SafetyNetTests(PushFixture):
    def poll(self):
        out = StringIO()
        with patch("services.connectors.sync.get_provider", return_value=FakeProvider()):
            call_command("sync_tickets", stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_a_source_that_is_pushing_is_left_to_its_pushes(self):
        self.enable()
        now = timezone.now()
        Connector.objects.filter(pk=self.zendesk.pk).update(last_push_at=now, last_synced_at=now)
        FakeProvider.queued = [remote()]
        self.assertIn("synced 0 connector(s)", self.poll())
        self.assertFalse(Ticket.objects.exists())

    def test_and_polled_again_after_an_hour_or_when_a_push_was_left_waiting(self):
        self.enable()
        now = timezone.now()
        FakeProvider.queued = [remote()]
        Connector.objects.filter(pk=self.zendesk.pk).update(
            last_push_at=now, last_synced_at=now - timedelta(minutes=56)
        )
        self.assertIn("synced 1 connector(s): 1 new", self.poll())

        Connector.objects.filter(pk=self.zendesk.pk).update(
            last_push_at=now, last_synced_at=now, sync_requested_at=now
        )
        self.assertIn("synced 1 connector(s)", self.poll())

    def test_a_source_without_push_is_polled_as_before(self):
        FakeProvider.queued = [remote()]
        self.assertIn("synced 1 connector(s): 1 new", self.poll())


class InboundSignalTests(Fixture):
    def setUp(self):
        super().setUp()
        self.hook = Connector.objects.create(
            organisation=self.org, provider="webhook", name="Product", department="cs"
        )
        self.hook.set_credentials({"token": "hook-secret"})
        self.hook.save()
        self.url = f"/api/v1/connectors/{self.hook.pk}/inbound/"

    def send(self, payload):
        return self.client.post(
            self.url, json.dumps(payload), content_type="application/json",
            HTTP_X_ALFRED_TOKEN="hook-secret",
        )  # fmt: skip

    def usage(self, external_id="evt-1", **fields):
        return {
            "external_id": external_id,
            "kind": "usage",
            "customer_email": "sam@pizzahut.com",
            **fields,
        }

    def test_a_signal_lands_on_the_record_its_customers_email_names(self):
        response = self.send({"signals": [self.usage(sentiment="positive", note="Loves it")]})
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(
            response.data,
            {"created": 0, "updated": 0, "unmatched": 0, "signals": 1, "signals_unmatched": 0},
        )
        signal = Signal.objects.get()
        self.assertEqual(
            (signal.customer, signal.connector, signal.source, signal.kind, signal.sentiment),
            (self.pizza, self.hook, "webhook", "usage", 1),
        )
        self.assertEqual(
            (signal.record_model, signal.record_id, signal.external_id),
            ("inbound", self.hook.pk, "evt-1"),
        )
        self.assertTrue(DirtyRecord.objects.filter(customer=self.pizza).exists())
        self.assertFalse(Ticket.objects.exists())
        # No text: nothing of the note is anywhere on the row.
        self.assertNotIn("Loves", json.dumps(list(Signal.objects.values()), default=str))

    def test_an_account_domain_lands_on_the_account_and_marks_its_organisation(self):
        self.send({"signals": [self.usage(customer_email="ops@kfc.co.uk")]})
        signal = Signal.objects.get()
        self.assertEqual((signal.account, signal.customer), (self.kfc_uk, None))
        self.assertTrue(DirtyRecord.objects.filter(account=self.kfc_uk).exists())
        self.assertTrue(DirtyRecord.objects.filter(customer=self.kfc).exists())

    def test_the_same_id_again_updates_its_own_row(self):
        self.send({"signals": [self.usage(), self.usage("evt-2")]})
        self.send({"signals": [self.usage(sentiment="negative")]})
        self.assertEqual(Signal.objects.count(), 2)
        self.assertEqual(Signal.objects.get(external_id="evt-1").sentiment, -1)

    def test_another_webhooks_same_id_is_another_signal(self):
        other = Connector.objects.create(organisation=self.org, provider="webhook", name="Other")
        other.set_credentials({"token": "hook-secret"})
        other.save()
        self.send({"signals": [self.usage()]})
        self.url = f"/api/v1/connectors/{other.pk}/inbound/"
        self.send({"signals": [self.usage()]})
        self.assertEqual(Signal.objects.count(), 2)

    def test_one_that_matches_nobody_is_counted_and_dropped(self):
        response = self.send({"signals": [self.usage(customer_email="who@nowhere.example")]})
        self.assertEqual((response.data["signals"], response.data["signals_unmatched"]), (0, 1))
        self.assertFalse(Signal.objects.exists())

    def test_a_bad_signal_refuses_the_whole_request_with_its_sentence(self):
        response = self.send({"signals": [self.usage(), self.usage("evt-2", kind="ticket")]})
        self.assertEqual(response.status_code, 400)
        self.assertIn("kind must be one of", response.data["detail"])
        self.assertFalse(Signal.objects.exists())
        many = self.send({"signals": [self.usage(str(n)) for n in range(501)]})
        self.assertEqual(
            (many.status_code, many.data["detail"]), (400, "Send up to 500 in `signals`.")
        )

    def test_tickets_and_signals_can_arrive_together(self):
        ticket = {
            "external_id": "T-1",
            "title": "Export broken",
            "requester_email": "sam@pizzahut.com",
        }
        response = self.send({"tickets": [ticket], "signals": [self.usage()]})
        self.assertEqual((response.data["created"], response.data["signals"]), (1, 1))

    def test_a_ticket_only_request_answers_as_it_always_did(self):
        ticket = {
            "external_id": "T-1",
            "title": "Export broken",
            "requester_email": "sam@pizzahut.com",
        }
        response = self.send(ticket)
        self.assertEqual(response.data, {"created": 1, "updated": 0, "unmatched": 0})

    def test_deleting_the_webhook_deletes_its_signals(self):
        self.send({"signals": [self.usage()]})
        self.hook.delete()
        self.assertFalse(Signal.objects.exists())

    def test_a_wrong_secret_files_nothing(self):
        response = self.client.post(
            self.url, json.dumps({"signals": [self.usage()]}), content_type="application/json",
            HTTP_X_ALFRED_TOKEN="wrong",
        )  # fmt: skip
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Signal.objects.exists())
