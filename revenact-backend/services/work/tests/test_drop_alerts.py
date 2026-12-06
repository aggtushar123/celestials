"""Integration tier: a health drop through Recommended work (live health
spec, delivery 2). One open item per record; told at once and by name, in
the app and by Slack DM; a second reason tells nobody again; the tick's
scoped pass leaves every other record alone; something new since a
dismissal comes back inside the cooldown."""

from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from core.models import AuditEvent
from services.accounts.models import Organisation
from services.connectors.models import Connector, SlackLink
from services.connectors.providers.base import ProviderError
from services.health.models import Signal as HealthSignal
from services.notifications.models import Notification
from services.work import drop_alerts
from services.work.recommend import refresh
from services.work.tests.recommend_fixtures import RecommendFixture

POST = "services.connectors.providers.slack.SlackProvider.post_message"


class DropAlertFixture(RecommendFixture):
    def setUp(self):
        self.only("health_drop")

    def flag(self, on, *flags, kind="ticket", ago=timedelta(0)):
        return HealthSignal.objects.create(
            organisation=self.org,
            customer=on,
            source="webhook",
            kind=kind,
            record_model=kind,
            record_id=HealthSignal.objects.count() + 1,
            occurred_at=timezone.now() - ago,
            risk_flags=list(flags),
        )

    def told(self, user):
        return list(
            Notification.objects.filter(recipient=user)
            .values_list("message", "link")
            .order_by("id")
        )

    def scoped(self, *customers):
        return refresh(
            Organisation.objects.get(pk=self.org.pk),
            today=self.today,
            only={"customers": {c.pk for c in customers}, "accounts": set()},
        )

    def slack(self, *, scopes=("channels:read", "chat:write"), team="T1"):
        connector = Connector.objects.create(
            organisation=self.org,
            provider="slack",
            department="cs",
            name="Slack",
            status=Connector.Status.CONNECTED,
            config={"team_id": team, "scopes": list(scopes)},
        )
        connector.set_credentials({"bot_token": "xoxb-test"})
        connector.save(update_fields=["credentials"])
        return connector

    def link(self, user, slack_user_id, team="T1"):
        link = SlackLink(
            organisation=self.org,
            user=user,
            team_id=team,
            slack_user_id=slack_user_id,
            name=user.name,
            scopes=["chat:write"],
        )
        link.set_credentials({"access_token": "xoxp-test"})
        link.save()
        return link


class AnnounceTests(DropAlertFixture):
    def test_the_queue_owner_and_the_record_owner_are_told_at_once_by_name(self):
        self.flag(self.pizza, "p1_ticket")
        result = self.refresh_now()
        [rec] = self.recs(kind="health_drop")
        # Carl owns Pizza Hut; in manager mode it waits in Mona's queue.
        self.assertEqual((rec.recipient, rec.suggested_assignee), (self.mona, self.csm))
        self.assertEqual((result.created, result.notified), (1, 2))
        message = "Pizza Hut needs attention: A critical ticket is open"
        self.assertEqual(self.told(self.mona), [(message, "/work/mine?kind=suggestion")])
        self.assertEqual(self.told(self.csm), [(message, f"/organizations/{self.pizza.pk}")])

    def test_a_second_drop_the_same_day_is_told_too(self):
        """Not held to the one "recommendations waiting" notice a day."""
        self.flag(self.pizza, "p1_ticket")
        self.refresh_now()
        self.flag(self.dough, "escalation", kind="activity")
        self.refresh_now()
        self.assertEqual(len(self.told(self.mona)), 2)

    def test_a_second_reason_updates_the_item_and_tells_nobody_again(self):
        self.flag(self.pizza, "p1_ticket")
        self.refresh_now()
        self.flag(self.pizza, "cancellation_intent", kind="email")
        result = self.refresh_now()
        [rec] = self.recs(kind="health_drop")
        self.assertEqual(
            rec.why["facts"], ["Cancellation language in an email", "A critical ticket is open"]
        )
        self.assertEqual((result.created, result.updated, result.notified), (0, 1, 0))
        self.assertEqual(len(self.told(self.mona)), 1)

    def test_other_kinds_are_still_counted_into_one_notice_a_day(self):
        self.only("renewal_due")
        self.refresh_now()
        [(message, _)] = self.told(self.mona)
        self.assertIn("recommend", message)

    def test_the_person_who_ran_it_is_skipped(self):
        self.flag(self.pizza, "p1_ticket")
        refresh(Organisation.objects.get(pk=self.org.pk), today=self.today, actor=self.mona)
        self.assertEqual(self.told(self.mona), [])
        self.assertEqual(len(self.told(self.csm)), 1)

    def test_the_alert_is_audited_with_counts_and_never_a_name(self):
        self.flag(self.pizza, "p1_ticket")
        self.refresh_now()
        [rec] = self.recs(kind="health_drop")
        event = AuditEvent.objects.get(action="work.health_drop_alert")
        self.assertEqual(event.metadata, {"told": 2, "slack": 0})
        self.assertEqual((event.target_id, event.target_repr), (str(rec.pk), str(rec)))
        self.assertNotIn("Pizza", event.target_repr)


class SlackDmTests(DropAlertFixture):
    def test_a_linked_person_gets_a_dm_from_the_bot(self):
        self.slack()
        self.link(self.mona, "U0MONA")
        self.flag(self.pizza, "p1_ticket")
        with patch(POST, return_value="1.2") as post:
            self.refresh_now()
        [rec] = self.recs(kind="health_drop")
        post.assert_called_once()
        creds = post.call_args.args[0]
        sent = post.call_args.kwargs
        self.assertEqual(creds, {"bot_token": "xoxb-test"})
        self.assertEqual(sent["channel"], "U0MONA")
        self.assertEqual(sent["key"], f"health_drop:{rec.pk}:{self.mona.pk}")
        self.assertTrue(
            sent["text"].startswith("Pizza Hut needs attention: A critical ticket is open\n")
        )
        self.assertTrue(sent["text"].endswith("/work/mine?kind=suggestion"))
        event = AuditEvent.objects.get(action="work.health_drop_alert")
        self.assertEqual(event.metadata, {"told": 2, "slack": 1})

    def test_no_dm_without_the_scope_a_link_or_the_same_slack_workspace(self):
        self.flag(self.pizza, "p1_ticket")
        self.link(self.csm, "U0CARL", team="T-OTHER")
        with patch(POST) as post:
            self.refresh_now()  # no Slack connection at all
            self.assertEqual(len(self.told(self.mona)), 1)
        post.assert_not_called()

        Notification.objects.all().delete()
        self.recs().delete()
        self.slack(scopes=("channels:read",))  # connected, may not post
        self.link(self.mona, "U0MONA")
        with patch(POST) as post:
            self.refresh_now()
        post.assert_not_called()
        self.assertEqual(len(self.told(self.mona)), 1)

    def test_a_lost_link_gets_no_dm(self):
        self.slack()
        link = self.link(self.mona, "U0MONA")
        SlackLink.objects.filter(pk=link.pk).update(status=SlackLink.Status.LOST)
        self.flag(self.pizza, "p1_ticket")
        with patch(POST) as post:
            self.refresh_now()
        post.assert_not_called()

    def test_slack_refusing_never_loses_the_in_app_notice(self):
        self.slack()
        self.link(self.mona, "U0MONA")
        self.flag(self.pizza, "p1_ticket")
        with (
            patch(POST, side_effect=ProviderError("Slack: channel_not_found")),
            self.assertLogs("services.work.drop_alerts", "WARNING") as logs,
        ):
            result = self.refresh_now()
        self.assertEqual(result.failed, [])
        self.assertEqual(len(self.told(self.mona)), 1)
        self.assertNotIn("channel_not_found", "".join(logs.output))  # its class only


class ScopedRefreshTests(DropAlertFixture):
    def test_the_ticks_pass_makes_only_health_drops_for_its_records(self):
        self.flag(self.pizza, "p1_ticket")
        self.flag(self.dough, "p1_ticket")
        result = self.scoped(self.pizza)
        self.assertEqual(result.created, 1)
        self.assertEqual([rec.customer for rec in self.recs()], [self.pizza])

    def test_it_leaves_other_records_open_items_alone(self):
        dough = self.make_rec("health_drop", on=self.dough, recipient=self.mona)
        renewal = self.make_rec("renewal_due", on=self.pizza, recipient=self.mona)
        result = self.scoped(self.pizza)  # nothing holds on Pizza Hut or Dough Co
        self.assertEqual(result.expired, 0)
        dough.refresh_from_db()
        renewal.refresh_from_db()
        self.assertEqual((dough.status, renewal.status), ("open", "open"))

    def test_it_expires_its_own_records_item_once_nothing_holds(self):
        stale = self.make_rec("health_drop", on=self.pizza, recipient=self.mona)
        result = self.scoped(self.pizza)
        stale.refresh_from_db()
        self.assertEqual((result.expired, stale.status), (1, "expired"))


class HeldBackTests(DropAlertFixture):
    def dismiss(self, ago):
        return self.make_rec(
            "health_drop",
            on=self.pizza,
            recipient=self.mona,
            status="dismissed",
            value=0,
            decided_by=self.mona,
            decided_at=timezone.now() - ago,
        )

    def test_the_same_event_stays_dismissed_for_the_cooldown(self):
        self.flag(self.pizza, "p1_ticket", ago=timedelta(days=2))
        self.dismiss(timedelta(days=1))
        self.assertEqual(self.refresh_now().created, 0)

    def test_a_new_event_since_the_dismissal_comes_back(self):
        self.flag(self.pizza, "p1_ticket", ago=timedelta(days=2))
        self.dismiss(timedelta(days=1))
        self.flag(self.pizza, "cancellation_intent", kind="email")
        self.assertEqual(self.refresh_now().created, 1)


class MessageTests(DropAlertFixture):
    def test_it_is_the_name_and_the_reasons_cut_to_fit(self):
        rec = self.make_rec("health_drop", on=self.pizza, recipient=self.mona, facts=("A" * 600,))
        self.assertEqual(len(drop_alerts.message_for(rec)), 500)
        bare = self.make_rec("health_drop", on=self.dough, recipient=self.mona, facts=())
        self.assertEqual(drop_alerts.message_for(bare), "Dough Co needs attention")
