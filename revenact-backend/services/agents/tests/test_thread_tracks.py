"""Slack message choices CH-6 on a thread (an email, a helpdesk ticket): the
bundle opens with "What should I do?", holds the agent's own steps as the
task track and ends with a diagnosis led by the message, whose next steps
are planned from what it finds. The model, Jira and mail are fakes."""

from django.utils import timezone

from core.models import AuditEvent
from services.agents import diagnose_plan as planner
from services.agents import intake_bundles
from services.agents.actions import slack_replies
from services.agents.models import AgentBundle
from services.agents.policy import policy_for
from services.agents.prompt import ThreadAnswer
from services.agents.tests.intake_fixtures import diagnosis_off
from services.agents.tests.ticket_led_fixtures import TicketLedFixture
from services.connectors.models import SlackChannel, SlackLink
from services.knowledge.models import FunctionOwner

CHOOSE, DIAGNOSE, NOTE, JIRA = "message.choose", "record.diagnose", "note.create", "jira.create"
TITLE = "Pizza Hut: SSO logins loop after the reset"


class ThreadTrackTests(TicketLedFixture):
    def setUp(self):
        super().setUp()
        self.jira_connector(department="")
        _, self.thread = self.ticket_thread(self.pizza)
        self.ctx, self.route = self.thread_ctx(self.thread)
        self.line = self.thread_line(self.ctx, "ticket ")

    def note_item(self, title="Login loop after reset"):
        return {
            "kind": NOTE,
            "record": self.ctx.thread_ref,
            "title": "Log the login loop",
            "rationale": "Keep it on record.",
            "evidence": [self.line],
            "payload": {"title": title, "body": "Admins are locked out since Monday."},
        }

    def place(self, *items, **kwargs):
        return intake_bundles.place(
            self.org,
            self.thread,
            self.route,
            "cs",
            ThreadAnswer(TITLE, "Admins are locked out after the password reset.", list(items)),
            self.ctx,
            policy_for(self.org),
            timezone.now(),
            **kwargs,
        )

    def steps(self, bundle):
        return list(bundle.steps.order_by("position"))

    def test_a_tickets_bundle_asks_first_and_offers_the_diagnosis_last(self):
        bundle = self.place(self.note_item()).bundle
        steps = self.steps(bundle)
        self.assertEqual(
            [(s.kind, s.position) for s in steps], [(CHOOSE, 1), (NOTE, 2), (DIAGNOSE, 3)]
        )
        self.assertEqual([s.payload.get("track") for s in steps[1:]], ["task", "diagnose"])
        self.assertEqual(
            steps[0].payload["options"],
            [
                {"key": "task", "label": "File the note"},
                {"key": "diagnose", "label": "Diagnose first"},
            ],
        )
        self.assertEqual(steps[0].payload["primary"], "task")
        # The bundle is about the message, never about the choice.
        self.assertEqual(bundle.title, TITLE)

    def test_no_step_and_no_call_for_a_diagnosis_makes_no_bundle(self):
        self.assertIsNone(self.place().bundle)

    def test_with_the_diagnosis_on_never_the_bundle_is_as_before(self):
        diagnosis_off(self.org)
        bundle = self.place(self.note_item()).bundle
        self.assertEqual([s.kind for s in self.steps(bundle)], [NOTE])

    def test_choosing_the_steps_skips_the_diagnosis(self):
        bundle = self.place(self.note_item()).bundle
        choose, note, diagnose = self.steps(bundle)
        response = self.run_step(self.csm, bundle, choose, {"choice": "task"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([s.status for s in self.steps(bundle)], ["applied", "proposed", "skipped"])
        self.assertEqual(self.run_step(self.csm, bundle, note).status_code, 200)
        self.assertEqual(self.steps(bundle)[1].status, "applied")

    def test_choosing_to_diagnose_plans_the_next_steps_from_what_is_found(self):
        bundle = self.place(self.note_item()).bundle
        choose, _, diagnose = self.steps(bundle)
        self.model(
            plan=[
                self.step_of(NOTE, title="SSO loop", body="Admins loop after the reset."),
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
            ]
        )
        self.assertEqual(
            self.run_step(self.csm, bundle, choose, {"choice": "diagnose"}).status_code, 200
        )
        response = self.run_step(self.csm, bundle, diagnose)
        self.assertEqual(response.status_code, 200, response.content)
        steps = self.steps(bundle)
        self.assertEqual(
            [(s.kind, s.status) for s in steps],
            [
                (CHOOSE, "applied"),
                (NOTE, "skipped"),
                (DIAGNOSE, "applied"),
                (NOTE, "proposed"),
                (JIRA, "proposed"),
            ],
        )
        self.assertTrue(all(s.payload["planned"] for s in steps[3:]))
        # The message that led it is what every reader of the bundle is shown.
        self.assertIn(TITLE, self.search_mock.call_args.args[1][0]["content"])
        told = self.plan_mock.call_args.args[1][0]["content"]
        self.assertIn(f'What came in: "{TITLE}', told)
        self.assertIn("a message about them came in", self.plan_mock.call_args.args[0])
        self.assertTrue(AuditEvent.objects.filter(action="agent_plan.made").exists())

    def diagnose_with(self, plan):
        bundle = self.place(self.note_item()).bundle
        choose, _, diagnose = self.steps(bundle)
        self.model(plan=plan)
        self.run_step(self.csm, bundle, choose, {"choice": "diagnose"})
        response = self.run_step(self.csm, bundle, diagnose)
        self.assertEqual(response.status_code, 200, response.content)
        return bundle, self.steps(bundle)

    def post_of(self, channel, **fields):
        fields.setdefault("text", "Pizza Hut's admins are locked out after the reset.")
        return self.step_of("slack.reply", channel_id=channel.pk, **fields)

    def test_with_no_slack_connection_a_plan_never_posts(self):
        _, steps = self.diagnose_with([self.step_of("slack.reply", channel_id=1, text="Found.")])
        self.assertEqual([s.kind for s in steps], [CHOOSE, NOTE, DIAGNOSE])

    def test_a_plan_may_post_in_a_channel_alfred_reads_last_and_naming_the_issue(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        bundle, steps = self.diagnose_with(
            [
                self.post_of(
                    channel, text_with_issue="Pizza Hut is locked out. Logged as {issue}."
                ),
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
            ]
        )
        self.assertEqual([s.kind for s in steps[3:]], [JIRA, "slack.reply"])
        post = steps[4]
        self.assertEqual(post.title, "Post in #support")
        self.assertEqual(
            (post.payload["connector_id"], post.payload["channel"], post.payload["post"]),
            (slack.pk, "C0SUPPORT", True),
        )
        self.assertEqual(
            post.payload["text"],
            "Pizza Hut is locked out. Logged as {{step 4.ticket_key}} ({{step 4.ticket_url}}).",
        )
        # The planner was told which channels, by row id, and how to post.
        told = self.plan_mock.call_args.args[1][0]["content"]
        self.assertIn(f"Slack channels: {channel.pk}: #", told)
        self.assertIn('"channel_id"', self.plan_mock.call_args.args[0])
        detail = self.client_for(self.csm).get(f"/api/v1/agents/bundles/{bundle.pk}/").json()
        shown = detail["steps"][4]
        self.assertEqual(shown["question"], "Post in #support what was found?")
        self.assertEqual(shown["preview"]["slack"]["channel"], "#support")
        self.assertFalse(shown["preview"]["slack"]["in_thread"])

    def test_the_post_goes_out_as_a_new_message_on_its_own_yes(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        bundle, steps = self.diagnose_with([self.post_of(channel)])
        self.assertEqual(self.slack.posts, [])
        response = self.run_step(self.csm, bundle, steps[3])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.steps(bundle)[3].status, "applied")
        [posted] = self.slack.posts
        self.assertEqual((posted["channel"], posted["thread_ts"]), ("C0SUPPORT", ""))
        self.assertEqual(posted["text"], "Pizza Hut's admins are locked out after the reset.")

    def test_the_post_names_the_issue_once_the_issue_is_made(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        bundle, steps = self.diagnose_with(
            [
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
                self.post_of(channel, text_with_issue="Locked out. Logged as {issue}."),
            ]
        )
        self.assertEqual(self.run_step(self.csm, bundle, steps[3]).status_code, 200)
        issue = self.steps(bundle)[3]
        self.assertEqual(issue.status, "applied", issue.error)
        self.assertEqual(self.run_step(self.csm, bundle, steps[4]).status_code, 200)
        post = self.steps(bundle)[4]
        self.assertEqual(post.status, "applied", post.error)
        [posted] = self.slack.posts
        self.assertIn(issue.result["ticket_key"], posted["text"])
        self.assertNotIn("{{", posted["text"])

    def linked(self, user, slack_id, team="T0ACME"):
        return SlackLink.objects.create(
            organisation=self.org,
            user=user,
            team_id=team,
            slack_user_id=slack_id,
            name=user.name,
            credentials="test-only",
        )

    def engineer_on_pizza(self):
        eve = self.engineer()
        # Pizza Hut's Engineering owner, so she may open it.
        FunctionOwner.objects.create(customer=self.pizza, function="engineering", user=eve)
        return eve

    def test_the_post_mentions_the_member_the_plan_named(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        eve = self.engineer_on_pizza()
        self.linked(eve, "U0EVE")
        bundle, steps = self.diagnose_with([self.post_of(channel, mention_id=eve.pk)])
        post = steps[3]
        self.assertEqual(
            post.payload["mention"],
            {"member_id": eve.pk, "name": "Eve Engineer", "slack_user_id": "U0EVE", "by": "link"},
        )
        # A linked account needs no lookup.
        self.assertEqual(self.slack.asked_who, [])
        self.assertEqual(post.title, "Post in #support for Eve Engineer")
        detail = self.client_for(self.csm).get(f"/api/v1/agents/bundles/{bundle.pk}/").json()
        shown = detail["steps"][3]
        self.assertEqual(
            shown["question"], "Post in #support what was found, and mention Eve Engineer?"
        )
        self.assertTrue(shown["preview"]["slack"]["excerpt"].startswith("@Eve Engineer Pizza Hut"))
        self.assertEqual(self.run_step(self.csm, bundle, post).status_code, 200)
        [posted] = self.slack.posts
        self.assertEqual(
            posted["text"], "<@U0EVE> Pizza Hut's admins are locked out after the reset."
        )
        self.assertEqual(posted["mentions"], {"U0EVE"})
        # The step keeps the plain words.
        self.assertNotIn("<@", self.steps(bundle)[3].payload["text"])

    def test_only_a_member_who_may_open_the_record_and_slack_knows_is_named(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        eve = self.engineer_on_pizza()
        stranger = self.engineer(email="stranger.eng@acme.io", name="Sam Stranger")
        self.linked(stranger, "U0SAM")
        # Carl may open it, but his Slack account is in another Slack workspace.
        elsewhere = self.csm
        self.linked(elsewhere, "U0CARL", team="T0OTHER")
        for member in (eve, stranger, elsewhere):
            with self.subTest(member=member.name):
                bundle = self.place(self.note_item(f"Loop for {member.name}")).bundle
                choose, _, diagnose = self.steps(bundle)
                self.model(plan=[self.post_of(channel, mention_id=member.pk)])
                self.run_step(self.csm, bundle, choose, {"choice": "diagnose"})
                self.assertEqual(self.run_step(self.csm, bundle, diagnose).status_code, 200)
                post = self.steps(bundle)[3]
                # The post stands; it names nobody.
                self.assertEqual(post.kind, "slack.reply")
                self.assertNotIn("mention", post.payload)
                AgentBundle.objects.filter(pk=bundle.pk).delete()

    def test_a_member_without_a_link_is_matched_by_email(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        eve = self.engineer_on_pizza()
        self.slack.by_email[eve.email] = "U0EVE"
        bundle, steps = self.diagnose_with([self.post_of(channel, mention_id=eve.pk)])
        post = steps[3]
        self.assertEqual(
            post.payload["mention"],
            {"member_id": eve.pk, "name": "Eve Engineer", "slack_user_id": "U0EVE", "by": "email"},
        )
        # Only the chosen member was asked about, and their email is not kept.
        self.assertEqual(self.slack.asked_who, [eve.email])
        self.assertNotIn(eve.email, str(post.payload))
        self.assertEqual(self.run_step(self.csm, bundle, post).status_code, 200)
        [posted] = self.slack.posts
        self.assertTrue(posted["text"].startswith("<@U0EVE> "))
        self.assertEqual(posted["mentions"], {"U0EVE"})

    def test_an_email_slack_no_longer_matches_posts_without_the_mention(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        eve = self.engineer_on_pizza()
        self.slack.by_email[eve.email] = "U0EVE"
        bundle, steps = self.diagnose_with([self.post_of(channel, mention_id=eve.pk)])
        for now in ("", "U0SOMEONEELSE"):
            self.slack.by_email[eve.email] = now
            self.assertEqual(slack_replies.mention_now(steps[3].payload, slack), "")
        self.slack.by_email[eve.email] = "U0EVE"
        type(eve).objects.filter(pk=eve.pk).update(is_active=False)
        self.assertEqual(slack_replies.mention_now(steps[3].payload, slack), "")

    def test_a_link_lost_since_the_plan_posts_without_the_mention(self):
        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        eve = self.engineer_on_pizza()
        link = self.linked(eve, "U0EVE")
        bundle, steps = self.diagnose_with([self.post_of(channel, mention_id=eve.pk)])
        SlackLink.objects.filter(pk=link.pk).update(status=SlackLink.Status.LOST)
        self.assertEqual(self.run_step(self.csm, bundle, steps[3]).status_code, 200)
        [posted] = self.slack.posts
        self.assertEqual(posted["text"], "Pizza Hut's admins are locked out after the reset.")
        self.assertEqual(posted["mentions"], set())

    def test_a_channel_the_plan_was_not_offered_drops_the_step(self):
        slack = self.slack_connector()
        mine = SlackChannel.objects.get(connector=slack)
        outside = SlackChannel.objects.create(
            connector=slack,
            channel_id="C0SHARED",
            name="pizza-hut",
            is_member=True,
            external_shared=True,
        )
        archived = SlackChannel.objects.create(
            connector=slack, channel_id="C0OLD", name="old", is_member=True, is_archived=True
        )
        # Sales' channels are not Carl's (CS) to read.
        theirs = self.slack_connector(department="sales", channel="C0SALES", name="sales")
        hidden = SlackChannel.objects.get(connector=theirs)
        offered = planner.post_channels(self.csm)
        self.assertEqual(list(offered), [mine.pk])
        for channel in (outside, archived, hidden):
            self.assertNotIn(channel.pk, offered)
        _, steps = self.diagnose_with([self.post_of(outside)])
        self.assertEqual([s.kind for s in steps], [CHOOSE, NOTE, DIAGNOSE])

    def test_a_post_moved_or_shared_since_never_carries_the_jira_link(self):
        from services.agents.actions import slack_replies

        slack = self.slack_connector()
        channel = SlackChannel.objects.get(connector=slack)
        _, steps = self.diagnose_with([self.post_of(channel)])
        payload = steps[3].payload
        self.assertEqual(slack_replies.open_keys(payload, live=True), ("ticket_key", "ticket_url"))
        moved = {**payload, "channel": "C0OTHER"}
        self.assertEqual(slack_replies.open_keys(moved, live=True), ())
        SlackChannel.objects.filter(pk=channel.pk).update(external_shared=True)
        self.assertEqual(slack_replies.open_keys(payload, live=True), ())

    def test_a_newer_message_replaces_the_steps_and_asks_once(self):
        bundle = self.place(self.note_item()).bundle
        again = self.place(self.note_item("Login loop, second report"), into=bundle)
        self.assertTrue(again.refreshed)
        steps = self.steps(again.bundle)
        self.assertEqual(
            [(s.kind, s.position) for s in steps], [(CHOOSE, 1), (NOTE, 2), (DIAGNOSE, 3)]
        )
        self.assertEqual(steps[1].payload["title"], "Login loop, second report")
