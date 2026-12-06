"""Integration tier: an agent's bundle answered from the phone or watch
(mobile spec AM-7). Yes runs every waiting step; No rejects; and a bundle
that would reach outside Alfred is never run by one tap or one word."""

from unittest.mock import patch

from services.agents import bundle_run
from services.agents.models import AgentBundle
from services.agents.tests.bundle_fixtures import BundleFixture, lifecycle, note
from services.customers.models import Note
from services.metrics.models import AgentAction

FEED = "/api/v1/mobile/feed/"
DECIDE = "/api/v1/mobile/decide/"
SLACK = ("slack.reply", {"text": "We're on it: the fix ships Friday."})
MAIL = ("mail.send_reply", {"body": "We're on it."})


class BundleDecideTests(BundleFixture):
    def decide(self, user, bundle, answer, **extra):
        body = {"ref": f"bundle:{bundle.pk}", "answer": answer, **extra}
        return self.client_for(user).post(DECIDE, body, format="json")

    def item(self, user, bundle):
        items = self.client_for(user).get(FEED).data["items"]
        return next(item for item in items if item["ref"] == f"bundle:{bundle.pk}")

    def test_the_feed_says_what_a_bundle_would_do_and_that_it_stays_inside(self):
        bundle = self.bundle_of(self.pizza, note(), lifecycle())
        item = self.item(self.csm, bundle)
        self.assertEqual((item["kind"], item["title"]), ("bundle", "Save Pizza Hut"))
        self.assertEqual(item["reasons"], ["File a note", "Change lifecycle stage"])
        self.assertEqual((item["yes"], item["no"], item["confirm"]), ("Run it", "Reject", []))
        self.assertEqual(item["record"]["name"], "Pizza Hut")

    def test_yes_runs_every_waiting_step(self):
        bundle = self.bundle_of(self.pizza, note(), lifecycle())
        response = self.decide(self.csm, bundle, "yes")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "done")
        bundle.refresh_from_db()
        self.assertEqual(bundle.status, AgentBundle.Status.DONE)
        self.assertEqual(Note.objects.filter(customer=self.pizza).count(), 1)
        self.pizza.refresh_from_db()
        self.assertEqual(self.pizza.lifecycle_stage, "renewal")

    def test_no_rejects_it_as_not_relevant_and_runs_nothing(self):
        bundle = self.bundle_of(self.pizza, note())
        response = self.decide(self.csm, bundle, "no")
        self.assertEqual((response.status_code, response.data["summary"]), (200, "Rejected"))
        bundle.refresh_from_db()
        self.assertEqual(bundle.reject_reason, "not_relevant")
        self.assertFalse(Note.objects.filter(customer=self.pizza).exists())

    def test_a_bundle_that_reaches_outside_is_not_run_by_one_tap(self):
        bundle = self.bundle_of(self.pizza, note(), SLACK, MAIL)
        self.assertEqual(
            self.item(self.csm, bundle)["confirm"], ["Reply in Slack", "Send an email reply"]
        )
        with patch.object(bundle_run, "run_bundle") as run:
            response = self.decide(self.csm, bundle, "yes")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.data,
            {
                "ref": f"bundle:{bundle.pk}",
                "status": "needs_confirmation",
                "confirm": ["Reply in Slack", "Send an email reply"],
            },
        )
        run.assert_not_called()
        bundle.refresh_from_db()
        self.assertEqual(bundle.status, AgentBundle.Status.WAITING)
        proposed = AgentAction.objects.filter(bundle=bundle, status="proposed").count()
        self.assertEqual(proposed, 3)
        self.assertFalse(Note.objects.filter(customer=self.pizza).exists())

    def test_confirmed_it_runs_all_of_it(self):
        bundle = self.bundle_of(self.pizza, note(), SLACK)
        with patch.object(bundle_run, "run_bundle") as run:
            response = self.decide(self.csm, bundle, "yes", confirmed=True)
        self.assertEqual((response.status_code, response.data["status"]), (200, "done"))
        reader, pk, body = run.call_args.args
        self.assertEqual((reader.pk, pk), (self.csm.pk, bundle.pk))
        ids = list(bundle.steps.order_by("position").values_list("pk", flat=True))
        self.assertEqual(body, {"steps": [{"id": pk, "selected": True} for pk in ids]})

    def test_no_never_needs_confirming(self):
        bundle = self.bundle_of(self.pizza, SLACK)
        self.assertEqual(self.decide(self.csm, bundle, "no").status_code, 200)

    def test_someone_who_cannot_read_it_finds_nothing(self):
        bundle = self.bundle_of(self.pizza, note())
        self.assertEqual(self.decide(self.stranger, bundle, "yes").status_code, 404)
        self.assertEqual(self.decide(self.other, bundle, "yes").status_code, 404)
        refs = [item["ref"] for item in self.client_for(self.other).get(FEED).data["items"]]
        self.assertNotIn(f"bundle:{bundle.pk}", refs)

    def test_a_bundle_already_run_says_so(self):
        bundle = self.bundle_of(self.pizza, note())
        self.decide(self.csm, bundle, "yes")
        again = self.decide(self.csm, bundle, "yes")
        self.assertEqual((again.status_code, again.data["status"]), (200, "already_decided"))
        self.assertEqual(Note.objects.filter(customer=self.pizza).count(), 1)

    def test_the_webs_own_refusal_is_passed_through(self):
        bundle = self.bundle_of(self.pizza, note())
        refusal = bundle_run.Refused(409, {"code": "BUNDLE_RUNNING", "detail": "It is running."})
        with patch.object(bundle_run, "run_bundle", side_effect=refusal):
            response = self.decide(self.csm, bundle, "yes")
        self.assertEqual((response.status_code, response.data["code"]), (409, "BUNDLE_RUNNING"))
