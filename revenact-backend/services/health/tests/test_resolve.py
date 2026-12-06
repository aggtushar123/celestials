"""A rubric covers the same records whoever is asking.

`services/segments/evaluate.py` is viewer-scoped on every path, so the whole
question for this module is *which principal* the segment is evaluated as.
These tests pin the answer from both sides: the same segment resolves to the
same ids no matter who owns it or who is logged in, and the viewer-scoped
calls next door keep giving their narrower answers unchanged.

The fixture is the segments app's own (Carl owns Pizza Hut, Dana owns Taco
Bell, and neither can open the other's), reused rather than rebuilt so the two
sets of claims are made about identical data.
"""

from decimal import Decimal
from pathlib import Path

from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from services.accounts.models import User
from services.customers.models import Customer, Ticket
from services.customers.scoping import SystemActor, visible_accounts, visible_customers
from services.health.models import Rubric, RubricVersion
from services.health.resolve import members_for_rubric, resolution_actor, rubrics_for
from services.segments.evaluate import member_ids
from services.segments.tests.fixtures import SegmentFixture, rule

HEALTHY = rule("health_score", "gt", 0)
NOBODY = rule("health_score", "gt", 100)
TICKETED = rule("open_tickets", "gt", 0)


class PrincipalTests(SegmentFixture):
    """What `resolution_actor` is, and the one fact it gained for this."""

    def test_it_is_the_organisation_acting_as_itself(self):
        actor = resolution_actor(self.org)
        self.assertIsInstance(actor, SystemActor)
        self.assertEqual(actor.organisation, self.org)

    def test_it_answers_organisation_id_as_the_compiler_asks(self):
        # services/segments/compiler.py reads `user.organisation_id` on every
        # compile (attributes_for) and again in `_parent`.
        self.assertEqual(resolution_actor(self.org).organisation_id, self.org.pk)

    def test_it_still_has_no_department(self):
        # The guard that keeps this a whole-organisation principal and not an
        # impersonated person: a rule asking it for a department must break
        # loudly rather than quietly narrow. See SystemActor's docstring.
        self.assertFalse(hasattr(resolution_actor(self.org), "function"))

    def test_a_subclass_may_still_assign_organisation_id(self):
        # `agents.builder.WorkspaceWriter` subclasses SystemActor and assigns
        # this in its own __init__. It shipped as a property for exactly one
        # commit, and 29 agents tests failed on "property has no setter".
        from services.agents.builder import WorkspaceWriter

        self.assertEqual(WorkspaceWriter(self.org).organisation_id, self.org.pk)

    def test_it_reads_the_whole_tenant_and_only_that_tenant(self):
        actor = resolution_actor(self.org)
        self.assertEqual(
            sorted(visible_customers(actor).values_list("pk", flat=True)),
            sorted([self.pizza.pk, self.taco.pk]),
        )
        self.assertEqual(
            sorted(visible_accounts(actor).values_list("pk", flat=True)),
            sorted([self.emea.pk, self.west.pk]),
        )


class TenantWideTests(SegmentFixture):
    def ids(self, segment):
        return members_for_rubric(segment, today=self.today)

    def test_it_covers_records_the_segments_owner_cannot_open(self):
        segment = self.segment(owner=self.csm, rules=HEALTHY)
        self.assertEqual(self.ids(segment), sorted([self.pizza.pk, self.taco.pk]))

    def test_the_viewer_scoped_call_next_door_is_unchanged(self):
        segment = self.segment(owner=self.csm, rules=HEALTHY)
        self.assertEqual(member_ids(segment, self.csm, today=self.today), [self.pizza.pk])
        self.assertEqual(member_ids(segment, self.other, today=self.today), [self.taco.pk])

    def test_the_answer_does_not_depend_on_who_owns_the_segment(self):
        answers = {
            owner.email: self.ids(self.segment(owner=owner, rules=HEALTHY, name=owner.email))
            for owner in (self.csm, self.other, self.admin)
        }
        self.assertEqual(len(set(map(tuple, answers.values()))), 1, answers)

    def test_the_owners_capabilities_do_not_matter(self):
        # The wrinkle an owner-based design would have had to close: an owner
        # whose book does not span the tenant, or who loses a capability after
        # the bind. Here there is no owner in the question at all.
        segment = self.segment(owner=self.csm, rules=HEALTHY)
        before = self.ids(segment)
        User.objects.filter(pk=self.csm.pk).update(is_active=False)
        self.assertEqual(
            self.ids(self.segment(owner=self.csm, rules=HEALTHY, name="again")), before
        )

    def test_another_tenant_is_never_included(self):
        segment = self.segment(owner=self.admin, rules=HEALTHY)
        self.assertNotIn(self.globex.pk, self.ids(segment))

    def test_a_departmental_rule_does_not_narrow_it(self):
        # Carl is CS and would not count an Engineering ticket on his own
        # customer; the organisation counts every department's.
        Ticket.objects.create(
            customer=self.pizza,
            ticket_number="TKT-1",
            title="Latency",
            assignee_name="Support Team",
            status=Ticket.Status.OPEN,
            priority=Ticket.Priority.HIGH,
            department=User.Function.ENGINEERING,
            opened_at=self.today,
        )
        segment = self.segment(owner=self.csm, rules=TICKETED)
        self.assertEqual(member_ids(segment, self.csm, today=self.today), [])
        self.assertEqual(self.ids(segment), [self.pizza.pk])

    def test_an_account_segment_resolves_the_same_way(self):
        # The shape an Account scorecard bound to a segment takes (delivery 2).
        # `visible_accounts` has its own branch for the principal, so it gets
        # its own test.
        segment = self.segment(owner=self.csm, kind="account", rules=HEALTHY)
        self.assertEqual(member_ids(segment, self.csm, today=self.today), [self.emea.pk])
        self.assertEqual(self.ids(segment), sorted([self.emea.pk, self.west.pk]))


class PinsAndExclusionsTests(SegmentFixture):
    def ids(self, segment):
        return members_for_rubric(segment, today=self.today)

    def test_a_pin_the_owner_cannot_open_is_still_covered(self):
        # Viewer-scoped, this is empty: visibility is applied last, so a pin
        # the viewer cannot open is not theirs to see. Tenant-wide it stands,
        # which is what makes the rubric's coverage mean what the segment says.
        segment = self.segment(owner=self.csm, rules=NOBODY, pinned_ids=[self.taco.pk])
        self.assertEqual(member_ids(segment, self.csm, today=self.today), [])
        self.assertEqual(self.ids(segment), [self.taco.pk])

    def test_a_pin_from_another_tenant_is_not(self):
        segment = self.segment(owner=self.admin, rules=NOBODY, pinned_ids=[self.globex.pk])
        self.assertEqual(self.ids(segment), [])

    def test_exclusions_still_win(self):
        segment = self.segment(owner=self.admin, rules=HEALTHY, excluded_ids=[self.taco.pk])
        self.assertEqual(self.ids(segment), [self.pizza.pk])

    def test_the_ids_come_back_sorted_and_deduplicated(self):
        segment = self.segment(
            owner=self.admin, rules=HEALTHY, pinned_ids=[self.pizza.pk, self.pizza.pk]
        )
        ids = self.ids(segment)
        self.assertEqual(ids, sorted(set(ids)))


class ContainmentTests(SegmentFixture):
    """The grep that keeps an unscoped id set out of a response.

    `members_for_rubric` answers "what is this record scored out of", never
    "what may this person see". Task 8 adds `views.py` and `serializers.py` to
    this app; if either reaches for this function, that is the bug this test
    exists to catch. Modelled on the same containment check `services.brain`
    keeps over `ScopeActor`.
    """

    SERVICES = Path(__file__).resolve().parents[2]
    #: `preview.py` is here because it was checked: its counts are aggregates
    #: that identify nobody, and the one part of its payload that names records
    #: is narrowed to what the caller may open (`movers` / `movers_hidden`).
    #: This test caught it the first time it was added, which is the point.
    ALLOWED = {"resolve.py", "preview.py", "scoring.py", "nightly.py", "maintenance.py"}

    def callers(self):
        found = {}
        for path in self.SERVICES.rglob("*.py"):
            if "/tests/" in str(path) or path.name.startswith("test_"):
                continue
            if "members_for_rubric" in path.read_text():
                found[path.name] = str(path.relative_to(self.SERVICES))
        return found

    def test_no_view_or_serializer_calls_it(self):
        callers = self.callers()
        self.assertNotIn("views.py", callers)
        self.assertNotIn("serializers.py", callers)

    def test_its_callers_stay_the_declared_few(self):
        unexpected = {
            name: where for name, where in self.callers().items() if name not in self.ALLOWED
        }
        self.assertEqual(unexpected, {}, f"new caller of members_for_rubric: {unexpected}")


class RubricResolutionFixture(SegmentFixture):
    """Acme's book, plus rubrics over it. Pizza Hut is Enterprise, Taco Bell
    is not, and both are the tenant's own records."""

    def rubric(self, name, *, segment=None, priority=0, publish=True, **extra):
        extra.setdefault("applies_to", Rubric.AppliesTo.ORGANIZATION)
        rubric = Rubric.objects.create(
            organisation=self.org,
            name=name,
            segment=segment,
            priority=priority,
            **extra,
        )
        if publish:
            self.publish(rubric)
        return rubric

    def publish(self, rubric, number=None):
        return RubricVersion.objects.create(
            rubric=rubric,
            number=number if number is not None else rubric.versions.count() + 1,
            band_good_min=rubric.band_good_min,
            band_average_min=rubric.band_average_min,
        )

    def segment_over(self, name, ids, **extra):
        """A segment holding exactly `ids`, by pin, so the rules are not the
        thing under test here."""
        return self.segment(owner=self.admin, name=name, rules=NOBODY, pinned_ids=ids, **extra)

    def resolve(self, ids=None):
        return rubrics_for(
            self.org,
            Rubric.AppliesTo.ORGANIZATION,
            [self.pizza.pk, self.taco.pk] if ids is None else ids,
            today=self.today,
        )


class ResolutionTests(RubricResolutionFixture):
    def test_everything_falls_to_the_default(self):
        default = self.rubric("Alfred default")
        resolved = self.resolve()
        self.assertEqual(
            {record: version.rubric_id for record, version in resolved.items()},
            {self.pizza.pk: default.pk, self.taco.pk: default.pk},
        )

    def test_a_segment_rubric_beats_the_default_for_its_members(self):
        default = self.rubric("Alfred default")
        enterprise = self.rubric(
            "Enterprise", segment=self.segment_over("Enterprise", [self.pizza.pk]), priority=10
        )
        resolved = self.resolve()
        self.assertEqual(resolved[self.pizza.pk].rubric_id, enterprise.pk)
        self.assertEqual(resolved[self.taco.pk].rubric_id, default.pk)

    def test_the_higher_priority_wins_when_two_match(self):
        self.rubric("Alfred default")
        low = self.rubric("Low", segment=self.segment_over("Both low", [self.pizza.pk]), priority=1)
        high = self.rubric(
            "High", segment=self.segment_over("Both high", [self.pizza.pk]), priority=99
        )
        resolved = self.resolve()
        self.assertEqual(resolved[self.pizza.pk].rubric_id, high.pk)
        self.assertNotEqual(resolved[self.pizza.pk].rubric_id, low.pk)

    def test_first_match_wins_is_a_complete_rule(self):
        # Priority is a total order among live segment rubrics — the database
        # refuses a tie — so there is never a second tie-break to fall back on.
        self.rubric("Alfred default")
        self.rubric("A", segment=self.segment_over("A", [self.pizza.pk]), priority=5)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.rubric("B", segment=self.segment_over("B", [self.pizza.pk]), priority=5)

    def test_the_newest_published_version_is_the_one_that_resolves(self):
        default = self.rubric("Alfred default")
        self.publish(default)
        newest = self.publish(default)
        self.assertEqual(self.resolve()[self.pizza.pk].pk, newest.pk)
        self.assertEqual(self.resolve()[self.pizza.pk].number, 3)

    def test_a_draft_never_resolves(self):
        default = self.rubric("Alfred default")
        self.rubric(
            "Unpublished",
            segment=self.segment_over("Enterprise", [self.pizza.pk]),
            priority=10,
            publish=False,
        )
        self.assertEqual(self.resolve()[self.pizza.pk].rubric_id, default.pk)

    def test_an_archived_rubric_never_resolves(self):
        default = self.rubric("Alfred default")
        archived = self.rubric(
            "Retired", segment=self.segment_over("Enterprise", [self.pizza.pk]), priority=10
        )
        archived.is_archived = True
        archived.save(update_fields=["is_archived"])
        self.assertEqual(self.resolve()[self.pizza.pk].rubric_id, default.pk)

    def test_a_tenant_with_no_published_default_resolves_nothing_for_the_rest(self):
        enterprise = self.rubric(
            "Enterprise", segment=self.segment_over("Enterprise", [self.pizza.pk]), priority=10
        )
        resolved = self.resolve()
        self.assertEqual(resolved[self.pizza.pk].rubric_id, enterprise.pk)
        # Absent, not None: callers read a .get().
        self.assertNotIn(self.taco.pk, resolved)

    def test_another_tenants_rubric_is_not_a_candidate(self):
        Rubric.objects.create(
            organisation=self.other_org,
            name="Globex default",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
        )
        self.assertEqual(self.resolve(), {})

    def test_the_other_record_types_rubric_is_not_a_candidate(self):
        self.rubric("Accounts default", applies_to=Rubric.AppliesTo.ACCOUNT)
        self.assertEqual(self.resolve(), {})

    def test_no_records_asks_nothing(self):
        self.rubric("Alfred default")
        with self.assertNumQueries(0):
            self.assertEqual(self.resolve([]), {})

    def test_duplicate_ids_are_asked_once(self):
        default = self.rubric("Alfred default")
        resolved = self.resolve([self.pizza.pk, self.pizza.pk])
        self.assertEqual(resolved, {self.pizza.pk: resolved[self.pizza.pk]})
        self.assertEqual(resolved[self.pizza.pk].rubric_id, default.pk)

    def test_a_segment_rubric_covers_records_its_owner_cannot_open(self):
        # The whole point of HRA-3, now through resolution: Carl owns the
        # segment and cannot open Taco Bell, and Taco Bell is still covered.
        default = self.rubric("Alfred default")
        tenant_wide = self.rubric(
            "Tenant wide",
            segment=self.segment(
                owner=self.csm, name="Everything", rules=NOBODY, pinned_ids=[self.taco.pk]
            ),
            priority=10,
        )
        resolved = self.resolve()
        self.assertEqual(resolved[self.taco.pk].rubric_id, tenant_wide.pk)
        self.assertEqual(resolved[self.pizza.pk].rubric_id, default.pk)


class ResolutionCostTests(RubricResolutionFixture):
    """O(rubrics), never O(records) — the claim the design rests on."""

    def setUp(self):
        self.rubric("Alfred default")
        self.rubric(
            "Enterprise", segment=self.segment_over("Enterprise", [self.pizza.pk]), priority=10
        )

    def more_customers(self, count):
        return [
            Customer.objects.create(
                organisation=self.org,
                name=f"Filler {index}",
                owner=self.admin,
                health_score=Decimal("5.0"),
            ).pk
            for index in range(count)
        ]

    def cost(self, ids):
        with CaptureQueriesContext(connection) as captured:
            rubrics_for(self.org, Rubric.AppliesTo.ORGANIZATION, ids, today=self.today)
        return len(captured)

    def test_a_page_of_twenty_five_costs_what_a_page_of_two_costs(self):
        two = self.cost([self.pizza.pk, self.taco.pk])
        twenty_five = self.cost(self.more_customers(23) + [self.pizza.pk, self.taco.pk])
        self.assertEqual(twenty_five, two, "resolution is running per record")

    def test_the_cost_is_four_queries_for_one_segment_rubric(self):
        # One for the candidate rubrics (joining each segment and its tenant),
        # one for their versions, one for those versions' frozen components,
        # and one for the single segment rubric's membership.
        #
        # Two deliberate trades net out to the number it started at. The
        # components prefetch *added* one — every caller that scores a record
        # walks `version.components`, so without it a page of 25 paid 25
        # queries to render one column. Joining `segment__organisation` *saved*
        # one, which `members_for_rubric` was spending to build the resolution
        # principal.
        #
        # Pinned exactly rather than bounded loosely, so a regression that adds
        # a query per rubric — or per row — fails here instead of merely
        # running slower in production.
        self.assertEqual(self.cost([self.pizza.pk, self.taco.pk]), 4)

    def test_another_segment_rubric_costs_one_more_evaluation(self):
        before = self.cost([self.pizza.pk, self.taco.pk])
        self.rubric("SMB", segment=self.segment_over("SMB", [self.taco.pk]), priority=5)
        after = self.cost([self.pizza.pk, self.taco.pk])
        self.assertGreater(after, before)
        self.assertLessEqual(after - before, 3)

    def test_a_segment_rubric_reads_only_the_records_asked_about(self):
        # `limit_to`: resolving two records must not read the ids of a segment
        # that matches two hundred. Proved by the SQL, not by timing.
        self.more_customers(30)
        broad = self.segment(owner=self.admin, name="Everyone", rules=HEALTHY)
        self.rubric("Broad", segment=broad, priority=20)
        with CaptureQueriesContext(connection) as captured:
            rubrics_for(
                self.org,
                Rubric.AppliesTo.ORGANIZATION,
                [self.pizza.pk, self.taco.pk],
                today=self.today,
            )
        narrowed = [q for q in captured.captured_queries if "IN (" in q["sql"]]
        self.assertTrue(narrowed, "membership was not narrowed to the records asked about")
