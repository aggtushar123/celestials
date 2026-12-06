"""A jira.create step with no project (the connection names none): the
runner's one project is used, several are asked about, none offers to
create one (`POST .../jira-project/`). Jira is a fake: nothing is created."""

from unittest.mock import patch

from django.core.cache import cache
from django.db import transaction
from django.test import override_settings

from core.models import AuditEvent
from services.agents.actions.diagnose import new_key
from services.agents.outside import jira_projects, sentences, tools
from services.agents.tests.outside_fixtures import OutsideFixture
from services.connectors.models import JiraLink
from services.connectors.providers.base import ProviderError

DETAIL = "/api/v1/agents/bundles/{}/"
STEP = "/api/v1/agents/bundles/{}/steps/{}/"
STEP_RUN = "/api/v1/agents/bundles/{}/steps/{}/run/"
PROJECT = "/api/v1/agents/bundles/{}/steps/{}/jira-project/"
ONE = [{"id": "KAN", "name": "Kanban board", "detail": "KAN"}]
SEVERAL = [
    {"id": "SUP", "name": "Support", "detail": "SUP"},
    {"id": "ENG", "name": "Engineering", "detail": "ENG"},
    {"id": "KAN", "name": "Kanban board", "detail": "KAN"},
]


# Linking off whatever the developer's .env says: the connection acts.
@override_settings(ATLASSIAN_OAUTH_CLIENT_ID="", ATLASSIAN_OAUTH_CLIENT_SECRET="")
class JiraProjectChoiceTests(OutsideFixture):
    def setUp(self):
        super().setUp()
        self.board = self.jira_connector(project="")
        _, self.thread = self.slack_thread(self.pizza)
        self.bundle = self.outside_bundle(
            self.thread, ("jira.create", self.jira_payload(self.board, project=""))
        )
        self.made = self.bundle.steps.get()
        task = [{"id": "10001", "name": "Task", "detail": ""}]
        self.jira.types.update({"ENG": task, "KAN": task, "CE": task})
        # The tests count Jira's reads: none kept from before.
        cache.clear()

    def shown(self, user=None):
        body = self.client_for(user or self.csm).get(DETAIL.format(self.bundle.pk)).json()
        return body["steps"][0]

    def create(self, body, user=None):
        """As Alice by default: she may run the step and manages integrations
        (the connection's account makes projects only for such a reader)."""
        return self.client_for(user or self.admin).post(
            PROJECT.format(self.bundle.pk, self.made.pk),
            body,
            format="json",
            HTTP_USER_AGENT="tests/1",
        )

    def audited(self):
        return list(AuditEvent.objects.filter(action="jira.project_created").order_by("pk"))

    # --- one project ------------------------------------------------------

    def test_the_one_project_is_shown_and_used_at_run(self):
        self.jira.project_rows = list(ONE)
        step = self.shown()
        preview = step["preview"]["jira"]
        self.assertEqual(
            (preview["project"], preview["needs_project"], step["question"]), ("KAN", False, None)
        )
        self.assertEqual(self.run_all_steps(self.csm, self.bundle).status_code, 200)
        self.made.refresh_from_db()
        self.assertEqual(self.made.status, "applied", self.made.error)
        self.assertEqual(self.made.payload["project"], "KAN")
        [key] = self.jira.created
        self.assertEqual(self.jira.issues[key]["fields"]["project"], {"key": "KAN"})

    def test_a_page_and_its_run_share_one_read(self):
        self.jira.project_rows = list(ONE)
        self.shown()
        self.shown()
        self.run_all_steps(self.csm, self.bundle)
        self.assertEqual(self.jira.project_reads, 1)

    # --- several projects -------------------------------------------------

    def test_several_projects_ask_which(self):
        self.jira.project_rows = list(SEVERAL)
        step = self.shown()
        preview = step["preview"]["jira"]
        self.assertEqual(preview["project"], "")
        self.assertTrue(preview["needs_project"])
        self.assertEqual(
            preview["project_choices"],
            [
                {"key": "ENG", "name": "Engineering"},
                {"key": "KAN", "name": "Kanban board"},
                {"key": "SUP", "name": "Support"},
            ],
        )
        self.assertFalse(preview["can_create_project"])
        self.assertEqual(step["question"], "Which Jira project should this ticket go in?")
        # Run without choosing: the last-resort sentence, nothing made.
        self.run_all_steps(self.csm, self.bundle)
        self.made.refresh_from_db()
        self.assertEqual(
            (self.made.error, self.jira.created), ("Choose a Jira project, then Retry.", [])
        )
        self.retry(self.csm, self.made, {"project": "ENG"})
        self.made.refresh_from_db()
        self.assertEqual((self.made.status, self.made.payload["project"]), ("applied", "ENG"))

    def test_the_choices_stop_at_twenty(self):
        self.jira.project_rows = [
            {"id": f"P{n:02d}", "name": f"Project {n:02d}", "detail": ""} for n in range(30)
        ]
        self.assertEqual(len(self.shown()["preview"]["jira"]["project_choices"]), 20)

    def test_a_project_not_in_the_runners_list_is_refused(self):
        self.jira.project_rows = list(SEVERAL)
        answer = self.client_for(self.csm).patch(
            STEP.format(self.bundle.pk, self.made.pk),
            {"fields": {"project": "OPS"}},
            format="json",
        )
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(
            answer.json()["steps"][str(self.made.pk)], {"project": ["Choose a Jira project."]}
        )

    def test_a_guided_step_run_takes_the_project(self):
        self.jira.project_rows = list(SEVERAL)
        # A guided bundle (a diagnosis after it) whose first step is the Jira issue.
        self.bundle.delete()
        self.bundle = self.outside_bundle(
            self.thread,
            ("jira.create", self.jira_payload(self.board, project="")),
            ("record.diagnose", {"key": new_key()}),
        )
        steps = list(self.bundle.steps.order_by("position"))
        self.made = steps[0]
        shown = self.client_for(self.csm).get(DETAIL.format(self.bundle.pk)).json()["steps"][0]
        self.assertEqual(shown["question"], "Which Jira project should this ticket go in?")
        refused = self.client_for(self.csm).post(
            STEP_RUN.format(self.bundle.pk, self.made.pk),
            {"fields": {"project": "OPS"}},
            format="json",
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        ran = self.client_for(self.csm).post(
            STEP_RUN.format(self.bundle.pk, self.made.pk),
            {"fields": {"project": "KAN"}},
            format="json",
        )
        self.assertEqual(ran.status_code, 200, ran.content)
        self.made.refresh_from_db()
        self.assertEqual((self.made.status, self.made.payload["project"]), ("applied", "KAN"))

    # --- no project -------------------------------------------------------

    def test_no_project_offers_to_create_one(self):
        self.jira.project_rows = []
        preview = self.shown(self.admin)["preview"]["jira"]
        self.assertEqual(
            (
                preview["needs_project"],
                preview["project_choices"],
                preview["can_create_project"],
                preview["suggested_project"],
            ),
            (True, [], True, {"name": "Customer Escalations", "key": "CE"}),
        )

    def test_a_taken_key_is_made_unique(self):
        self.jira.project_rows = []
        self.jira.taken_keys = {"CE", "CE2"}
        preview = self.shown(self.admin)["preview"]["jira"]
        self.assertEqual(
            preview["suggested_project"], {"name": "Customer Escalations", "key": "CE3"}
        )

    def test_an_account_that_cant_create_is_told_so(self):
        self.jira.project_rows = []
        self.jira.may_create_projects = False
        preview = self.shown(self.admin)["preview"]["jira"]
        self.assertEqual(
            (preview["can_create_project"], preview["suggested_project"]), (False, None)
        )

    def test_creating_the_project_sets_it_and_answers_the_bundle(self):
        self.jira.project_rows = []
        answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual(answer.status_code, 201, answer.content)
        self.assertEqual(self.jira.made_projects, [("CE", "Customer Escalations")])
        step = answer.json()["bundle"]["steps"][0]
        self.assertEqual(
            (step["preview"]["jira"]["project"], step["preview"]["jira"]["needs_project"]),
            ("CE", False),
        )
        self.made.refresh_from_db()
        self.assertEqual(self.made.payload["project"], "CE")
        event = AuditEvent.objects.get(action="jira.project_created")
        self.assertEqual(
            event.metadata,
            {
                "bundle": self.bundle.pk,
                "step": self.made.pk,
                "connector": self.board.pk,
                "key": "CE",
                "as": "connection",
                "outcome": "ok",
                "step_set": True,
            },
        )
        self.assertEqual((event.outcome, event.user_agent), ("success", "tests/1"))
        self.assertEqual(self.run_all_steps(self.csm, self.bundle).status_code, 200)
        self.made.refresh_from_db()
        self.assertEqual(self.made.status, "applied", self.made.error)

    def test_the_body_is_checked(self):
        for body, field in (
            ({"name": "", "key": "CE"}, "name"),
            ({"name": "x" * 81, "key": "CE"}, "name"),
            ({"name": "Escalations", "key": "ce"}, "key"),
            ({"name": "Escalations", "key": "C"}, "key"),
            ({"name": "Escalations", "key": "CUSTOMERESC1"}, "key"),
            ({"name": "Escalations", "key": "CE", "lead": "x"}, "lead"),
        ):
            with self.subTest(body=body):
                answer = self.create(body)
                self.assertEqual(answer.status_code, 400)
                self.assertIn(field, answer.json())
        self.assertEqual(self.jira.made_projects, [])

    def test_a_key_jira_already_has_is_a_field_error(self):
        self.jira.taken_keys = {"CE"}
        answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual(
            (answer.status_code, answer.json()),
            (400, {"key": ["Jira already has a project with this key. Try another."]}),
        )
        [event] = self.audited()
        self.assertEqual(
            (event.outcome, event.actor_id, event.metadata),
            (
                "failure",
                self.admin.pk,
                {
                    "bundle": self.bundle.pk,
                    "step": self.made.pk,
                    "connector": self.board.pk,
                    "key": "CE",
                    "as": "connection",
                    "outcome": "taken",
                },
            ),
        )
        self.assertEqual(event.user_agent, "tests/1")

    def test_jiras_refusal_is_a_plain_403(self):
        self.jira.project_refusal = tools.CantCreateProject(jira_projects.CANT_CREATE)
        answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(
            answer.json(),
            {
                "code": "CANT_CREATE_PROJECT",
                "detail": "Your Jira account can't create projects. "
                "Ask a Jira admin, or choose an existing project.",
            },
        )
        [event] = self.audited()
        self.assertEqual((event.outcome, event.metadata["outcome"]), ("failure", "cant_create"))

    def test_only_someone_who_may_run_the_step(self):
        answer = self.create({"name": "Customer Escalations", "key": "CE"}, user=self.other)
        self.assertIn(answer.status_code, (403, 404))
        self.assertEqual(self.jira.made_projects, [])
        # Nor does Jira get read for them.
        self.jira.project_rows = []
        reads = self.jira.project_reads
        self.client_for(self.other).get(DETAIL.format(self.bundle.pk))
        self.assertEqual(self.jira.project_reads, reads)

    def test_a_read_only_connection_is_refused(self):
        self.board.agents_can_act = False
        self.board.save(update_fields=["agents_can_act"])
        answer = self.create({"name": "Customer Escalations", "key": "CE"}, user=self.csm)
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(answer.json()["detail"], "Ask an admin to allow agents to act in Jira.")
        self.assertEqual(self.jira.made_projects, [])
        self.assertFalse(self.shown()["preview"]["jira"]["needs_project"])

    def test_another_kind_of_step_has_no_project_route(self):
        self.made.kind = "jira.assign"
        self.made.save(update_fields=["kind"])
        self.assertEqual(self.create({"name": "Escalations", "key": "CE"}).status_code, 404)

    # --- the connection's account: manage integrations (C1) ----------------

    def test_the_connections_account_makes_projects_only_for_an_integrations_manager(self):
        self.jira.project_rows = []
        preview = self.shown(self.csm)["preview"]["jira"]
        self.assertEqual(
            (preview["needs_project"], preview["can_create_project"], preview["suggested_project"]),
            (True, False, None),
        )
        self.assertEqual((self.jira.can_create_reads, self.jira.key_reads), (0, 0))
        answer = self.create({"name": "Customer Escalations", "key": "CE"}, user=self.csm)
        self.assertEqual(
            (answer.status_code, answer.json()),
            (
                403,
                {
                    "code": "CANT_CREATE_PROJECT",
                    "detail": "Only someone who manages integrations can create a Jira "
                    "project through the connection. Ask them, or choose an existing project.",
                },
            ),
        )
        self.assertEqual(self.jira.made_projects, [])
        [event] = self.audited()
        self.assertEqual(
            (event.outcome, event.actor_id, event.metadata["outcome"], event.metadata["as"]),
            ("failure", self.csm.pk, "cant_create", "connection"),
        )

    @override_settings(ATLASSIAN_OAUTH_CLIENT_ID="cid", ATLASSIAN_OAUTH_CLIENT_SECRET="secret")
    def test_a_persons_own_link_needs_no_integrations_right(self):
        self.jira.project_rows = []
        self.link_for(self.csm)
        preview = self.shown(self.csm)["preview"]["jira"]
        self.assertEqual(
            (preview["can_create_project"], preview["suggested_project"]),
            (True, {"name": "Customer Escalations", "key": "CE"}),
        )
        answer = self.create({"name": "Customer Escalations", "key": "CE"}, user=self.csm)
        self.assertEqual(answer.status_code, 201, answer.content)
        [event] = self.audited()
        self.assertEqual((event.metadata["as"], event.metadata["outcome"]), ("person", "ok"))

    # --- the lock re-checks (C2, I3) ---------------------------------------

    def test_a_step_that_already_has_a_project_is_refused_before_jira(self):
        self.made.payload = {**self.made.payload, "project": "ENG"}
        self.made.save(update_fields=["payload"])
        answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual(
            (answer.status_code, answer.json()),
            (409, {"code": "PROJECT_SET", "detail": "This step already has a Jira project."}),
        )
        self.assertEqual((self.jira.made_projects, self.audited()), ([], []))

    def raced(self, change):
        """Jira makes the project, then `change` happens before the lock."""
        self.jira.project_rows = []
        self.jira.on_project_made = change
        return self.create({"name": "Customer Escalations", "key": "CE"})

    def assert_made_but_not_set(self):
        self.assertEqual(self.jira.made_projects, [("CE", "Customer Escalations")])
        [event] = self.audited()
        self.assertEqual(
            (event.outcome, event.metadata["outcome"], event.metadata["step_set"]),
            ("success", "ok", False),
        )

    def test_a_project_set_meanwhile_is_kept(self):
        def choose():
            self.made.payload = {**self.made.payload, "project": "ENG"}
            self.made.save(update_fields=["payload"])

        answer = self.raced(choose)
        self.assertEqual((answer.status_code, answer.json()["code"]), (409, "PROJECT_SET"))
        self.made.refresh_from_db()
        self.assertEqual(self.made.payload["project"], "ENG")
        self.assert_made_but_not_set()

    def test_a_bundle_rejected_meanwhile_is_its_conflict(self):
        def reject():
            self.bundle.status = "rejected"
            self.bundle.rejected_by = self.csm
            self.bundle.save(update_fields=["status", "rejected_by"])

        answer = self.raced(reject)
        self.assertEqual((answer.status_code, answer.json()["code"]), (409, "BUNDLE_REJECTED"))
        self.made.refresh_from_db()
        self.assertEqual(self.made.payload["project"], "")
        self.assert_made_but_not_set()

    def test_a_step_removed_meanwhile_is_not_waiting(self):
        answer = self.raced(lambda: type(self.made).objects.filter(pk=self.made.pk).delete())
        self.assertEqual(
            (answer.status_code, answer.json()),
            (409, {"code": "STEP_NOT_WAITING", "detail": "Only a waiting step can be changed."}),
        )
        self.assert_made_but_not_set()

    def test_a_step_that_ran_meanwhile_is_not_waiting(self):
        def ran():
            type(self.made).objects.filter(pk=self.made.pk).update(status="applied")

        answer = self.raced(ran)
        self.assertEqual((answer.status_code, answer.json()["code"]), (409, "STEP_NOT_WAITING"))
        self.assert_made_but_not_set()

    def test_rights_lost_meanwhile_refuse(self):
        self.jira.project_rows = []
        # May run the step when asked first, no longer once Jira made the project.
        with patch("services.agents.outside_views.may_decide", side_effect=[True, False]):
            answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual((answer.status_code, answer.json()["code"]), (403, "CANT_RUN_STEP"))
        self.made.refresh_from_db()
        self.assertEqual(self.made.payload["project"], "")
        self.assert_made_but_not_set()

    # --- other answers ------------------------------------------------------

    def test_a_bundle_that_is_not_waiting_is_its_conflict(self):
        self.bundle.status = "rejected"
        self.bundle.rejected_by = self.csm
        self.bundle.save(update_fields=["status", "rejected_by"])
        answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual((answer.status_code, answer.json()["code"]), (409, "BUNDLE_REJECTED"))
        self.assertEqual(self.jira.made_projects, [])

    def test_jira_unconfirmed_and_refused_are_502_audited_and_forget_the_reads(self):
        for refusal, code, outcome in (
            (
                tools.Unconfirmed(sentences.JIRA_PROJECT_UNCONFIRMED),
                "JIRA_UNCONFIRMED",
                "unconfirmed",
            ),
            (tools.Refused("Jira is busy. Retry in a minute."), "JIRA_REFUSED", "refused"),
        ):
            with self.subTest(code=code):
                AuditEvent.objects.filter(action="jira.project_created").delete()
                self.jira.project_rows = []
                self.shown(self.admin)
                reads = self.jira.project_reads
                self.jira.project_refusal = refusal
                answer = self.create({"name": "Customer Escalations", "key": "CE"})
                self.assertEqual(
                    (answer.status_code, answer.json()),
                    (502, {"code": code, "detail": refusal.sentence}),
                )
                [event] = self.audited()
                self.assertEqual((event.outcome, event.metadata["outcome"]), ("failure", outcome))
                self.shown(self.admin)
                self.assertEqual(self.jira.project_reads, reads + 1)

    def test_a_failed_step_takes_a_new_project_then_retries(self):
        self.jira.project_rows = []
        self.run_all_steps(self.csm, self.bundle)
        self.made.refresh_from_db()
        self.assertEqual(self.made.status, "failed")
        answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual(answer.status_code, 201, answer.content)
        self.assertEqual(self.retry(self.admin, self.made).status_code, 200)
        self.made.refresh_from_db()
        self.assertEqual((self.made.status, self.made.payload["project"]), ("applied", "CE"))

    @override_settings(ATLASSIAN_OAUTH_CLIENT_ID="cid", ATLASSIAN_OAUTH_CLIENT_SECRET="secret")
    def test_a_link_lost_at_the_create_is_tool_blocked(self):
        link = self.link_for(self.admin, expires_in=0)
        refused = ProviderError("400", status=400, body={"error": "invalid_grant"})
        with patch("services.connectors.jira_links.http_json", side_effect=refused):
            answer = self.create({"name": "Customer Escalations", "key": "CE"})
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(
            answer.json(),
            {
                "code": "TOOL_BLOCKED",
                "detail": "Your Jira link stopped working. Link Jira again, "
                "or remove the link to act as Jira Bot.",
                "link": None,
            },
        )
        link.refresh_from_db()
        self.assertEqual(link.status, JiraLink.Status.LOST)
        self.assertEqual(self.jira.made_projects, [])

    # --- reads: never a token refresh, kept, forgotten (I1, I4, I5, M4, M5) -

    @override_settings(ATLASSIAN_OAUTH_CLIENT_ID="cid", ATLASSIAN_OAUTH_CLIENT_SECRET="secret")
    def test_a_preview_never_refreshes_a_token_nor_loses_a_link(self):
        self.jira.project_rows = list(SEVERAL)
        link = self.link_for(self.csm, expires_in=0)
        refused = ProviderError("400", status=400, body={"error": "invalid_grant"})
        with patch("services.connectors.jira_links.http_json", side_effect=refused) as refresh:
            preview = self.shown(self.csm)["preview"]["jira"]
        self.assertEqual(refresh.call_count, 0)
        link.refresh_from_db()
        self.assertEqual(link.status, JiraLink.Status.LINKED)
        self.assertFalse(preview["needs_project"])
        self.assertEqual(self.jira.project_reads, 0)

    def test_inside_a_transaction_only_kept_reads_are_used(self):
        from services.agents.outside.jira_projects import choice

        self.jira.project_rows = list(SEVERAL)
        with transaction.atomic():
            self.assertEqual(choice(self.made, self.csm), {})
        self.assertEqual(self.jira.project_reads, 0)
        warm = choice(self.made, self.csm)
        self.assertTrue(warm["needs_project"])
        with transaction.atomic():
            self.assertEqual(choice(self.made, self.csm), warm)
        self.assertEqual(self.jira.project_reads, 1)

    def test_the_suggestion_is_kept_with_the_reads(self):
        self.jira.project_rows = []
        self.shown(self.admin)
        self.shown(self.admin)
        self.assertEqual(
            (self.jira.project_reads, self.jira.can_create_reads, self.jira.key_reads), (1, 1, 1)
        )

    def test_a_failing_jira_is_not_asked_on_every_page(self):
        self.jira.project_failure = tools.ListFailed("JIRA_UNREACHABLE", "Jira didn't answer.", 502)
        self.assertFalse(self.shown()["preview"]["jira"]["needs_project"])
        self.shown()
        self.assertEqual(self.jira.project_reads, 1)

    def test_jira_that_cant_say_who_may_create_is_asked_again(self):
        self.jira.project_rows = []
        self.jira.may_create_projects = None
        preview = self.shown(self.admin)["preview"]["jira"]
        self.assertTrue(preview["can_create_project"])
        self.shown(self.admin)
        self.assertEqual(self.jira.can_create_reads, 2)

    def test_no_free_suggested_key_suggests_nothing(self):
        self.jira.project_rows = []
        self.jira.taken_keys = {"CE", *(f"CE{n}" for n in range(2, 10))}
        preview = self.shown(self.admin)["preview"]["jira"]
        self.assertEqual(
            (preview["can_create_project"], preview["suggested_project"]), (True, None)
        )

    def test_forget_drops_the_reads_of_the_keys_named(self):
        from services.connectors.jira_links import connection_seat

        seat = connection_seat(self.board)
        self.jira.project_rows = []
        self.assertIs(jira_projects.known(self.board, seat, "CE"), False)
        self.jira.project_rows = [{"id": "CE", "name": "Customer Escalations", "detail": "CE"}]
        self.assertIs(jira_projects.known(self.board, seat, "CE"), False)
        jira_projects.forget(self.board, seat, keys=("CE",))
        self.assertIs(jira_projects.known(self.board, seat, "CE"), True)
        self.assertEqual(self.jira.project_queries, ["CE", "CE"])

    # --- choosing ------------------------------------------------------------

    def test_the_same_project_again_reads_nothing(self):
        board = self.jira_connector(project="SUP")
        self.bundle.delete()
        self.bundle = self.outside_bundle(
            self.thread, ("jira.create", self.jira_payload(board, project="SUP"))
        )
        self.made = self.bundle.steps.get()
        answer = self.client_for(self.csm).patch(
            STEP.format(self.bundle.pk, self.made.pk),
            {"fields": {"project": "SUP", "summary": "Login loop"}},
            format="json",
        )
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(self.jira.project_reads, 0)

    def test_a_key_is_checked_exactly_among_creatable_projects(self):
        self.jira.project_rows = list(SEVERAL)
        answer = self.client_for(self.csm).patch(
            STEP.format(self.bundle.pk, self.made.pk),
            {"fields": {"project": "ENG"}},
            format="json",
        )
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(self.jira.project_queries[-1], "ENG")

    def test_jira_that_cant_list_keeps_the_key(self):
        self.jira.project_failure = tools.ListFailed("JIRA_UNREACHABLE", "Jira didn't answer.", 502)
        answer = self.client_for(self.csm).patch(
            STEP.format(self.bundle.pk, self.made.pk),
            {"fields": {"project": "OPS"}},
            format="json",
        )
        self.assertEqual(answer.status_code, 200, answer.content)
        self.made.refresh_from_db()
        self.assertEqual(self.made.payload["project"], "OPS")
