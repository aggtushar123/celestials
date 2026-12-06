"""Jira projects for a jira.create step that has none: the account's
Administer right, a key's being free, and a new Jira Software project led
by the account. Jira is a fake (`jira_fake`); the agents' tool turns its
refusals into sentences."""

from django.test import SimpleTestCase

from services.agents.outside import jira_projects, sentences, tools
from services.connectors.jira_links import Seat
from services.connectors.providers.jira import PROJECT_TEMPLATE, JiraProvider
from services.connectors.tests.jira_fake import use_jira

CONFIG = {"host": "acme.atlassian.net", "project": ""}
CREDS = {"email": "bot@acme.io", "api_token": "t"}


#: The connection's seat (no person's link).
SEAT = Seat(config=CONFIG, creds=CREDS, person=False, name="Jira Bot")


class JiraProjectProviderTests(SimpleTestCase):
    def setUp(self):
        self.api = use_jira(self)
        self.jira = JiraProvider()

    def test_administer_is_read_site_wide(self):
        self.assertFalse(self.jira.can_administer(CONFIG, CREDS))
        method, path, query, _ = self.api.calls[-1]
        self.assertEqual(
            (path, query), ("/rest/api/3/mypermissions", {"permissions": "ADMINISTER"})
        )
        self.api.permissions.add("ADMINISTER")
        self.assertTrue(self.jira.can_administer(CONFIG, CREDS))

    def test_creatable_projects_ask_jira_for_the_create_action(self):
        rows, _more = self.jira.projects(CONFIG, CREDS, action="create")
        self.assertEqual([r["id"] for r in rows], ["SUP", "ENG"])
        _, path, query, _ = self.api.calls[-1]
        self.assertEqual(
            (path, query),
            ("/rest/api/3/project/search", {"maxResults": "50", "action": "create"}),
        )
        rows, _more = self.jira.projects(CONFIG, CREDS, keys="SUP", action="create")
        self.assertEqual([r["id"] for r in rows], ["SUP"])
        self.assertEqual(
            self.api.calls[-1][2], {"maxResults": "50", "keys": "SUP", "action": "create"}
        )

    def test_the_pick_list_reads_every_project_as_before(self):
        self.jira.projects(CONFIG, CREDS, "sup")
        self.assertEqual(self.api.calls[-1][2], {"maxResults": "50", "query": "sup"})

    def test_a_key_in_use_is_not_free(self):
        self.assertFalse(self.jira.project_key_free(CONFIG, CREDS, "SUP"))
        self.assertTrue(self.jira.project_key_free(CONFIG, CREDS, "CE"))

    def test_a_project_is_made_led_by_the_account(self):
        lead = self.jira.myself(CONFIG, CREDS)["accountId"]
        key = self.jira.create_project(CONFIG, CREDS, key="CE", name="Escalations", lead=lead)
        self.assertEqual(key, "CE")
        method, path, _, body = self.api.calls[-1]
        self.assertEqual((method, path), ("POST", "/rest/api/3/project"))
        self.assertEqual(
            body,
            {
                "key": "CE",
                "name": "Escalations",
                "projectTypeKey": "software",
                "projectTemplateKey": PROJECT_TEMPLATE,
                "leadAccountId": "acc-bot",
                "assigneeType": "UNASSIGNED",
            },
        )


class JiraProjectToolTests(SimpleTestCase):
    def setUp(self):
        self.api = use_jira(self)
        self.tool = tools.JiraTool()
        self.connector = None

    def make(self, **kwargs):
        return self.tool.create_project(self.connector, **kwargs)

    def test_it_makes_the_project(self):
        made = self.make(key="CE", name="Escalations", seat=SEAT)
        self.assertEqual((made, self.api.projects["CE"]), ("CE", "Escalations"))

    def test_jiras_403_and_401_are_the_plain_sentence(self):
        for status in (401, 403):
            with self.subTest(status=status):
                self.api.refuse_next(r"POST /rest/api/3/project$", status)
                with self.assertRaises(tools.CantCreateProject) as caught:
                    self.tool.create_project(
                        self.connector, key="CE", name="Escalations", seat=SEAT
                    )
                self.assertEqual(caught.exception.sentence, jira_projects.CANT_CREATE)

    def test_a_key_in_use_is_its_field(self):
        with self.assertRaises(tools.ProjectTaken) as caught:
            self.make(key="SUP", name="Escalations", seat=SEAT)
        self.assertEqual(
            (caught.exception.field, caught.exception.sentence),
            ("key", sentences.PROJECT_KEY_TAKEN),
        )

    def test_a_name_in_use_is_its_field(self):
        self.api.refuse_next(
            r"POST /rest/api/3/project$", 400, {"errors": {"projectName": "In use."}}
        )
        with self.assertRaises(tools.ProjectTaken) as caught:
            self.make(key="CE", name="Support", seat=SEAT)
        self.assertEqual(
            (caught.exception.field, caught.exception.sentence),
            ("name", sentences.PROJECT_NAME_TAKEN),
        )

    def test_another_400_is_refused(self):
        self.api.refuse_next(
            r"POST /rest/api/3/project$", 400, {"errors": {"projectTemplateKey": "Bad."}}
        )
        with self.assertRaises(tools.Refused) as caught:
            self.make(key="CE", name="Escalations", seat=SEAT)
        self.assertNotIsInstance(caught.exception, (tools.ProjectTaken, tools.CantCreateProject))

    def test_who_the_account_is_failing_is_a_refusal_not_unconfirmed(self):
        for fail in (
            lambda: self.api.refuse_next(r"GET /rest/api/3/myself$", 500),
            lambda: self.api.refuse_next(r"GET /rest/api/3/myself$", 401),
            lambda: self.api.drop_next(r"GET /rest/api/3/myself$"),
        ):
            fail()
            with self.assertRaises(tools.Refused) as caught:
                self.make(key="CE", name="Escalations", seat=SEAT)
            self.assertNotIsInstance(caught.exception, tools.CantCreateProject)
        self.assertNotIn("CE", self.api.projects)

    def test_the_creatable_projects_through_the_tool(self):
        rows = self.tool.creatable_projects(self.connector, seat=SEAT)
        self.assertEqual([r["id"] for r in rows], ["SUP", "ENG"])
        self.assertEqual(self.api.calls[-1][2]["action"], "create")
        self.assertEqual(
            [r["id"] for r in self.tool.creatable_projects(self.connector, keys="ENG", seat=SEAT)],
            ["ENG"],
        )
        self.api.refuse_next("project/search", 500)
        with self.assertRaises(tools.ListFailed):
            self.tool.creatable_projects(self.connector, seat=SEAT)

    def test_a_lost_answer_is_unconfirmed(self):
        self.api.drop_next(r"POST /rest/api/3/project$")
        with self.assertRaises(tools.Unconfirmed):
            self.make(key="CE", name="Escalations", seat=SEAT)

    def test_who_may_create(self):
        self.assertFalse(self.tool.can_create_projects(self.connector, seat=SEAT))
        self.api.permissions.add("ADMINISTER")
        self.assertTrue(self.tool.can_create_projects(self.connector, seat=SEAT))
        self.api.refuse_next("mypermissions", 500)
        # Jira can't say: None (offered, never kept; its refusal answers the create).
        self.assertIsNone(self.tool.can_create_projects(self.connector, seat=SEAT))
