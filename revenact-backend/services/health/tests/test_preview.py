"""The preview: what a scorecard would do, and the proof it does nothing.

"Writes nothing" is the claim this feature rests on — the UI makes a preview
mandatory before publishing, so it runs on live books, repeatedly, by people
who are not engineers. Asserting it in a docstring is worth nothing; here it is
checked three ways: every record is re-read afterwards and compared field by
field, the whole payload is asked for twice and must be identical, and the SQL
is captured and searched for anything that is not a SELECT.
"""

from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from services.accounts.models import Organisation, User
from services.customers.models import Customer, HealthSnapshot
from services.health.models import Rubric, RubricComponent, RubricVersion
from services.health.preview import MAX_MOVERS, preview, records_for
from services.segments.models import Segment


class PreviewFixture(APITestCase):
    """A book of Organizations whose only measurable component is AI Pulse, so
    a test can set a record's score exactly by setting one field."""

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
        cls.other_org = Organisation.objects.create(name="Globex", currency="USD")

    def setUp(self):
        self.client.force_authenticate(self.admin)

    def customer(self, name, *, pulse=None, score="5.0", organisation=None, **extra):
        return Customer.objects.create(
            organisation=organisation or self.org,
            name=name,
            owner=self.admin,
            health_score=Decimal(score),
            ai_pulse_value=pulse,
            **extra,
        )

    def rubric(self, name="Alfred default", *, components=(("ai_pulse", "2.0"),), **extra):
        extra.setdefault("applies_to", Rubric.AppliesTo.ORGANIZATION)
        rubric = Rubric.objects.create(organisation=self.org, name=name, **extra)
        for position, (key, weight) in enumerate(components):
            RubricComponent.objects.create(
                rubric=rubric, key=key, weight=Decimal(weight), position=position
            )
        return rubric

    def publish(self, rubric, **bands):
        version = RubricVersion.objects.create(
            rubric=rubric,
            number=rubric.versions.count() + 1,
            band_good_min=bands.get("band_good_min", rubric.band_good_min),
            band_average_min=bands.get("band_average_min", rubric.band_average_min),
            published_by=self.admin,
        )
        for component in rubric.components.all():
            version.components.create(
                key=component.key,
                weight=component.weight,
                when_missing=component.when_missing,
                settings=component.settings,
                position=component.position,
            )
        return version

    def segment_over(self, name, ids):
        return Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name=name,
            kind=Segment.Kind.CUSTOMER,
            rules={"match": "all", "conditions": []},
            pinned_ids=ids,
        )

    def preview_of(self, rubric, viewer=None):
        # Not `run`: TestCase.run(result) is the test runner's own entry point,
        # and shadowing it hands the whole suite a TextTestResult as `rubric`.
        return preview(rubric, today=self.today, viewer=viewer or self.admin)


class WritesNothingTests(PreviewFixture):
    def setUp(self):
        super().setUp()
        self.pizza = self.customer("Pizza Hut", pulse=5, score="3.0")
        self.taco = self.customer("Taco Bell", pulse=1, score="9.0")
        self.default = self.rubric()

    def snapshot_of_everything(self):
        return sorted(
            Customer.objects.filter(organisation=self.org)
            .order_by("pk")
            .values_list("pk", "health_score", "health_score_override", "updated_at")
        )

    def test_no_customer_row_moves(self):
        before = self.snapshot_of_everything()
        self.preview_of(self.default)
        self.assertEqual(self.snapshot_of_everything(), before)

    def test_no_snapshot_is_captured(self):
        self.preview_of(self.default)
        self.assertEqual(HealthSnapshot.objects.count(), 0)

    def test_no_version_is_created(self):
        self.preview_of(self.default)
        self.assertEqual(RubricVersion.objects.count(), 0)

    def test_it_is_idempotent(self):
        self.assertEqual(self.preview_of(self.default), self.preview_of(self.default))

    def test_the_sql_contains_no_write(self):
        with CaptureQueriesContext(connection) as captured:
            self.preview_of(self.default)
        for query in captured.captured_queries:
            statement = query["sql"].strip().upper()
            self.assertFalse(
                statement.startswith(("INSERT", "UPDATE", "DELETE", "TRUNCATE")),
                f"preview wrote: {query['sql'][:200]}",
            )

    def test_the_cost_does_not_grow_with_the_book(self):
        # Warmed first: `User.has_capability` resolves through the identity
        # membership row and memoises on the user object, so the very first
        # preview in a test costs one query the next one does not. Measuring
        # from cold would make the baseline one too high and hide a real
        # per-row regression behind it.
        self.cost()
        small = self.cost()
        for index in range(20):
            self.customer(f"Filler {index}", pulse=3)
        self.assertEqual(self.cost(), small, "preview is scoring row by row")

    def test_the_cost_is_six_queries(self):
        # The book, the openable set, the scoring read, and the rubric's own
        # components and rivals. Pinned to the number so a per-row regression
        # fails here rather than merely running slower on a real book.
        self.cost()
        self.assertEqual(self.cost(), 6)

    def cost(self):
        with CaptureQueriesContext(connection) as captured:
            self.preview_of(self.default)
        return len(captured)


class PopulationTests(PreviewFixture):
    def test_a_draft_still_previews(self):
        # The whole point: see what a scorecard would do before publishing it.
        # `resolve.rubrics_for` skips drafts, so preview cannot use it.
        self.customer("Pizza Hut", pulse=5)
        draft = self.rubric()
        self.assertEqual(draft.status, "draft")
        self.assertEqual(self.preview_of(draft)["scored"], 1)

    def test_the_default_covers_the_whole_live_book(self):
        self.customer("Pizza Hut", pulse=5)
        self.customer("Taco Bell", pulse=1)
        self.assertEqual(len(records_for(self.rubric(), today=self.today)), 2)

    def test_an_archived_record_is_not_in_the_book(self):
        self.customer("Pizza Hut", pulse=5)
        self.customer("Gone", pulse=5, is_archived=True)
        self.assertEqual(len(records_for(self.rubric(), today=self.today)), 1)

    def test_a_churned_record_is_not_in_the_book(self):
        self.customer("Pizza Hut", pulse=5)
        self.customer("Left", pulse=5, churn_date=self.today - timedelta(days=1))
        self.assertEqual(len(records_for(self.rubric(), today=self.today)), 1)

    def test_another_tenants_records_are_never_in_the_book(self):
        self.customer("Pizza Hut", pulse=5)
        Customer.objects.create(
            organisation=self.other_org, name="Globex Corp", health_score=Decimal("5.0")
        )
        self.assertEqual(len(records_for(self.rubric(), today=self.today)), 1)

    def test_a_segment_rubric_covers_its_members_only(self):
        pizza = self.customer("Pizza Hut", pulse=5)
        self.customer("Taco Bell", pulse=1)
        segment = self.segment_over("Enterprise", [pizza.pk])
        rubric = self.rubric("Enterprise", segment=segment, priority=10)
        self.assertEqual(records_for(rubric, today=self.today), [pizza.pk])

    def test_a_published_segment_rubric_takes_records_from_the_default(self):
        pizza = self.customer("Pizza Hut", pulse=5)
        taco = self.customer("Taco Bell", pulse=1)
        enterprise = self.rubric(
            "Enterprise", segment=self.segment_over("Enterprise", [pizza.pk]), priority=10
        )
        self.publish(enterprise)
        self.assertEqual(records_for(self.rubric(), today=self.today), [taco.pk])

    def test_a_draft_segment_rubric_takes_nothing_from_anybody(self):
        # A draft does not resolve, so it cannot be claiming records yet.
        pizza = self.customer("Pizza Hut", pulse=5)
        taco = self.customer("Taco Bell", pulse=1)
        self.rubric("Enterprise", segment=self.segment_over("Enterprise", [pizza.pk]), priority=10)
        self.assertEqual(records_for(self.rubric(), today=self.today), sorted([pizza.pk, taco.pk]))

    def test_only_a_higher_priority_rival_takes_records(self):
        pizza = self.customer("Pizza Hut", pulse=5)
        segment = self.segment_over("Everything", [pizza.pk])
        lower = self.rubric("Low", segment=self.segment_over("Low", [pizza.pk]), priority=1)
        self.publish(lower)
        mine = self.rubric("Mine", segment=segment, priority=50)
        # The published rival ranks below this one, so it takes nothing.
        self.assertEqual(records_for(mine, today=self.today), [pizza.pk])

    def test_a_higher_priority_published_rival_does_take_them(self):
        pizza = self.customer("Pizza Hut", pulse=5)
        higher = self.rubric("High", segment=self.segment_over("High", [pizza.pk]), priority=99)
        self.publish(higher)
        mine = self.rubric("Mine", segment=self.segment_over("Mine", [pizza.pk]), priority=1)
        self.assertEqual(records_for(mine, today=self.today), [])

    def test_an_empty_book_previews_cleanly(self):
        result = self.preview_of(self.rubric())
        self.assertEqual(result["scored"], 0)
        self.assertEqual(result["movers"], [])
        self.assertEqual(result["distribution"]["after"], {"good": 0, "average": 0, "poor": 0})


class CountingTests(PreviewFixture):
    def test_an_overridden_record_is_excluded_and_reported(self):
        # A publish leaves its score where it is (HR-9), so counting it as
        # "unchanged" would pad the reassuring number with records the rubric
        # does not govern.
        self.customer("Pinned", pulse=1, score="9.0", health_score_override=Decimal("9.0"))
        self.customer("Normal", pulse=5, score="3.0")
        result = self.preview_of(self.rubric())
        self.assertEqual(result["overridden_excluded"], 1)
        self.assertEqual(result["scored"], 1)
        self.assertEqual(sum(result["moved"].values()), 1)
        self.assertNotIn("Pinned", [row["name"] for row in result["movers"]])

    def test_unscorable_counts_a_record_with_nothing_to_measure(self):
        self.customer("Blank", pulse=None, score="5.0")
        self.customer("Measured", pulse=5, score="5.0")
        result = self.preview_of(self.rubric())
        self.assertEqual(result["unscorable"], 1)
        self.assertEqual(result["scored"], 1)

    def test_an_empty_working_set_makes_everything_unscorable(self):
        # Reported rather than refused: "this rubric can score nothing" is the
        # most useful thing a preview can say about a configuration mistake.
        self.customer("Pizza Hut", pulse=5)
        empty = Rubric.objects.create(
            organisation=self.org, name="Empty", applies_to=Rubric.AppliesTo.ORGANIZATION
        )
        result = self.preview_of(empty)
        self.assertEqual(result["unscorable"], 1)
        self.assertEqual(result["scored"], 0)

    def test_the_three_populations_partition_the_resolved_set(self):
        self.customer("Pinned", pulse=5, health_score_override=Decimal("9.0"))
        self.customer("Blank", pulse=None)
        self.customer("Measured", pulse=5)
        rubric = self.rubric()
        result = self.preview_of(rubric)
        self.assertEqual(
            result["scored"] + result["overridden_excluded"] + result["unscorable"],
            len(records_for(rubric, today=self.today)),
        )

    def test_up_down_and_unchanged_are_counted(self):
        self.customer("Rising", pulse=5, score="3.0")
        self.customer("Falling", pulse=1, score="9.0")
        self.customer("Steady", pulse=3, score="5.0")
        result = self.preview_of(self.rubric())
        self.assertEqual(result["moved"], {"up": 1, "down": 1, "unchanged": 1})

    def test_the_distribution_is_counted_before_and_after(self):
        self.customer("Rising", pulse=5, score="3.0")
        self.customer("Falling", pulse=1, score="9.0")
        result = self.preview_of(self.rubric())
        self.assertEqual(result["distribution"]["before"], {"good": 1, "average": 0, "poor": 1})
        self.assertEqual(result["distribution"]["after"], {"good": 1, "average": 0, "poor": 1})

    def test_the_bands_being_moved_show_up_in_the_after_distribution(self):
        # Nothing about any score changes here — only what the scores are
        # *called*, which is the whole reason the cutoffs are versioned.
        self.customer("Eight", pulse=5, score="10.0")
        rubric = self.rubric()
        self.publish(rubric)
        rubric.band_good_min = Decimal("9.5")
        rubric.save(update_fields=["band_good_min"])
        result = self.preview_of(rubric)
        self.assertEqual(result["distribution"]["before"]["good"], 1)
        self.assertEqual(result["distribution"]["after"]["good"], 1)
        self.assertEqual(result["moved"], {"up": 0, "down": 0, "unchanged": 1})

    def test_the_before_band_is_read_by_the_published_cutoffs(self):
        self.customer("Seven", pulse=5, score="7.0")
        rubric = self.rubric()
        self.publish(rubric, band_good_min=Decimal("9.0"), band_average_min=Decimal("5.0"))
        result = self.preview_of(rubric)
        # Published good_min is 9.0, so a stored 7.0 currently reads Average.
        self.assertEqual(result["distribution"]["before"], {"good": 0, "average": 1, "poor": 0})


class MoverTests(PreviewFixture):
    def test_a_mover_carries_the_contracts_fields(self):
        self.customer("Initech", pulse=1, score="9.0")
        row = self.preview_of(self.rubric())["movers"][0]
        self.assertEqual(
            set(row),
            {"id", "name", "before", "after", "before_band", "after_band", "change"},
        )
        self.assertEqual(row["name"], "Initech")
        self.assertEqual(row["before"], "9.0")
        self.assertEqual(row["after"], "0.0")
        self.assertEqual(row["before_band"], "good")
        self.assertEqual(row["after_band"], "poor")
        self.assertEqual(row["change"], "-9.0")

    def test_a_record_that_did_not_move_is_not_a_mover(self):
        self.customer("Steady", pulse=3, score="5.0")
        self.assertEqual(self.preview_of(self.rubric())["movers"], [])

    def test_movers_are_the_largest_absolute_changes_either_way(self):
        self.customer("Small drop", pulse=3, score="5.5")
        self.customer("Big drop", pulse=1, score="9.0")
        self.customer("Big rise", pulse=5, score="1.0")
        names = [row["name"] for row in self.preview_of(self.rubric())["movers"]]
        self.assertEqual(names, ["Big drop", "Big rise", "Small drop"])

    def test_at_most_twenty_are_named(self):
        for index in range(MAX_MOVERS + 5):
            self.customer(f"Mover {index}", pulse=5, score="1.0")
        result = self.preview_of(self.rubric())
        self.assertEqual(len(result["movers"]), MAX_MOVERS)
        # The count is the whole population, not the truncated list.
        self.assertEqual(result["scored"], MAX_MOVERS + 5)
        self.assertEqual(result["moved"]["up"], MAX_MOVERS + 5)

    def test_ties_break_on_the_lower_id_so_the_twenty_are_stable(self):
        first = self.customer("A", pulse=5, score="1.0")
        second = self.customer("B", pulse=5, score="1.0")
        ids = [row["id"] for row in self.preview_of(self.rubric())["movers"]]
        self.assertEqual(ids, [first.pk, second.pk])


class PreviewEndpointTests(PreviewFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/preview/"

    def test_it_answers_the_contracts_shape(self):
        self.customer("Initech", pulse=1, score="9.0")
        response = self.client.post(self.url(self.rubric()))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.data),
            {
                "scored",
                "overridden_excluded",
                "unscorable",
                "distribution",
                "moved",
                "movers",
                "movers_hidden",
            },
        )
        self.assertEqual(set(response.data["distribution"]), {"before", "after"})
        self.assertEqual(set(response.data["moved"]), {"up", "down", "unchanged"})

    def test_it_takes_no_body(self):
        self.customer("Initech", pulse=1, score="9.0")
        self.assertEqual(self.client.post(self.url(self.rubric())).status_code, 200)

    def test_a_csm_cannot_preview(self):
        rubric = self.rubric()
        self.client.force_authenticate(self.csm)
        self.assertEqual(self.client.post(self.url(rubric)).status_code, 403)

    def test_another_tenants_rubric_is_a_404(self):
        theirs = Rubric.objects.create(
            organisation=self.other_org,
            name="Globex default",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
        )
        self.assertEqual(self.client.post(self.url(theirs)).status_code, 404)

    def test_an_archived_rubric_cannot_be_previewed(self):
        rubric = self.rubric("Enterprise", segment=self.segment_over("E", []), priority=5)
        rubric.is_archived = True
        rubric.save(update_fields=["is_archived"])
        self.assertEqual(self.client.post(self.url(rubric)).status_code, 404)

    def test_the_endpoint_writes_nothing_either(self):
        pizza = self.customer("Initech", pulse=1, score="9.0")
        self.client.post(self.url(self.rubric()))
        pizza.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("9.0"))
        self.assertEqual(HealthSnapshot.objects.count(), 0)


class NamedMoversAreScopedTests(PreviewFixture):
    """Counted, never named — `manage_health_rubric` is not `view_all_accounts`.

    A role a tenant invents can hold the capability that edits scorecards
    without the one that widens which records a person may open. The figures
    are tenant-wide because a scorecard's effect on the book does not depend on
    who is looking; the named movers are narrowed, because they identify
    records. `segments.evaluate.hidden_count` takes the same shape.

    Carl holds `manage_health_rubric` here but not `view_all_accounts`, so he
    can only open what he owns.
    """

    def setUp(self):
        super().setUp()
        from services.accounts.capabilities import Capability
        from services.accounts.models import Role

        self.editor_role = Role.objects.create(
            organisation=self.org,
            name="Scorecard editor",
            slug="scorecard-editor",
            permissions=[Capability.MANAGE_HEALTH_RUBRIC],
            is_system=False,
        )
        self.editor = User.objects.create_user(
            email="erin@acme.io",
            password="supersecret1",
            name="Erin Editor",
            organisation=self.org,
        )
        User.objects.filter(pk=self.editor.pk).update(role=self.editor_role)
        self.editor = User.objects.get(pk=self.editor.pk)

        self.mine = Customer.objects.create(
            organisation=self.org,
            name="Mine",
            owner=self.editor,
            health_score=Decimal("9.0"),
            ai_pulse_value=1,
        )
        self.theirs = Customer.objects.create(
            organisation=self.org,
            name="Somebody else's",
            owner=self.admin,
            health_score=Decimal("9.0"),
            ai_pulse_value=1,
        )
        self.rubric_under_test = self.rubric()

    def test_the_editor_holds_the_capability_but_not_view_all(self):
        from services.accounts.capabilities import Capability

        self.assertTrue(self.editor.has_capability(Capability.MANAGE_HEALTH_RUBRIC))
        self.assertFalse(self.editor.has_capability(Capability.VIEW_ALL_ACCOUNTS))

    def test_the_counts_cover_the_whole_book(self):
        result = self.preview_of(self.rubric_under_test, viewer=self.editor)
        self.assertEqual(result["scored"], 2)
        self.assertEqual(result["moved"]["down"], 2)
        self.assertEqual(result["distribution"]["before"]["good"], 2)

    def test_only_openable_movers_are_named(self):
        result = self.preview_of(self.rubric_under_test, viewer=self.editor)
        self.assertEqual([row["name"] for row in result["movers"]], ["Mine"])
        self.assertEqual(result["movers_hidden"], 1)

    def test_an_admin_sees_them_all(self):
        result = self.preview_of(self.rubric_under_test, viewer=self.admin)
        self.assertEqual(len(result["movers"]), 2)
        self.assertEqual(result["movers_hidden"], 0)

    def test_the_endpoint_scopes_them_too(self):
        self.client.force_authenticate(self.editor)
        response = self.client.post(f"/api/v1/health/rubrics/{self.rubric_under_test.pk}/preview/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["name"] for row in response.data["movers"]], ["Mine"])
        self.assertEqual(response.data["movers_hidden"], 1)
        self.assertEqual(response.data["scored"], 2)

    def test_no_unopenable_id_appears_anywhere_in_the_payload(self):
        result = self.preview_of(self.rubric_under_test, viewer=self.editor)
        self.assertNotIn(self.theirs.pk, [row["id"] for row in result["movers"]])
        self.assertNotIn("Somebody else's", repr(result))
