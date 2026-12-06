"""Publishing: the one write that moves a score, and everything it must not touch.

The claims under test, in the order they matter:

* a published version is a **copy**, so editing the working definition
  afterwards cannot rewrite what it said;
* `health_score_override` survives a publish (HR-9) — a human decision outranks
  the rubric;
* `HealthSnapshot` is untouched (HR-7, HR-8). History is what the score *was*;
  recomputing it would rewrite the past to match a decision taken today, and
  the trend chart's whole value is that it did not;
* the audit row names no customer (HRA-12).
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from core.models import AuditEvent
from services.accounts.models import Organisation, User
from services.customers.health import score_from
from services.customers.models import Customer, HealthSnapshot
from services.health import catalogue
from services.health.models import (
    Rubric,
    RubricComponent,
    RubricVersion,
    RubricVersionComponent,
)
from services.health.publish import CannotPublish, publish
from services.segments.models import Segment


class PublishFixture(APITestCase):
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

    def customer(self, name, *, pulse=None, score="5.0", **extra):
        return Customer.objects.create(
            organisation=self.org,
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

    def go(self, rubric, **kwargs):
        kwargs.setdefault("actor", self.admin)
        kwargs.setdefault("today", self.today)
        return publish(rubric, **kwargs)


class FreezingTests(PublishFixture):
    def test_the_first_publish_is_version_one(self):
        version, _recomputed, _kept, _moved = self.go(self.rubric())
        self.assertEqual(version.number, 1)

    def test_each_publish_adds_exactly_one_version(self):
        rubric = self.rubric()
        self.go(rubric)
        rubric.components.update(weight=Decimal("3.0"))
        version, *_ = self.go(rubric)
        self.assertEqual(version.number, 2)
        self.assertEqual(rubric.versions.count(), 2)

    def test_the_components_are_copied_not_referenced(self):
        rubric = self.rubric(components=(("ai_pulse", "2.0"), ("customer_touch", "4.0")))
        version, *_ = self.go(rubric)
        frozen = RubricVersionComponent.objects.filter(version=version)
        self.assertEqual(
            set(frozen.values_list("key", "weight")),
            {("ai_pulse", Decimal("2.0")), ("customer_touch", Decimal("4.0"))},
        )
        # A copy, not a pointer into the working set: it outlives the rows it
        # came from. (Comparing pks would not prove this; the two tables number
        # their rows independently and can coincide.)
        rubric.components.all().delete()
        self.assertEqual(frozen.count(), 2)

    def test_editing_the_working_set_afterwards_does_not_rewrite_history(self):
        rubric = self.rubric()
        version, *_ = self.go(rubric)
        rubric.components.update(weight=Decimal("9.0"))
        rubric.components.all().delete()
        RubricComponent.objects.create(rubric=rubric, key="nps", weight=Decimal("1.0"))
        frozen = list(version.components.all())
        self.assertEqual([(row.key, row.weight) for row in frozen], [("ai_pulse", Decimal("2.00"))])

    def test_the_bands_are_frozen_onto_the_version(self):
        rubric = self.rubric()
        rubric.band_good_min = Decimal("8.0")
        rubric.band_average_min = Decimal("5.0")
        rubric.save(update_fields=["band_good_min", "band_average_min"])
        version, *_ = self.go(rubric)
        self.assertEqual(version.band_good_min, Decimal("8.0"))
        self.assertEqual(version.band_average_min, Decimal("5.0"))

    def test_the_settings_and_policy_are_frozen_too(self):
        rubric = self.rubric(components=())
        RubricComponent.objects.create(
            rubric=rubric,
            key="customer_touch",
            weight=Decimal("4.0"),
            when_missing="zero",
            settings={"horizon_days": 120},
        )
        version, *_ = self.go(rubric)
        frozen = version.components.get()
        self.assertEqual(frozen.when_missing, "zero")
        self.assertEqual(frozen.settings, {"horizon_days": 120})

    def test_the_publisher_and_note_are_recorded(self):
        version, *_ = self.go(self.rubric(), note="Weighted pulse up")
        self.assertEqual(version.published_by, self.admin)
        self.assertEqual(version.note, "Weighted pulse up")

    def test_publishing_clears_the_pending_flag(self):
        rubric = self.rubric()
        self.assertTrue(rubric.has_unpublished_changes())
        self.go(rubric)
        self.assertFalse(rubric.has_unpublished_changes())


class RefusalTests(PublishFixture):
    def test_an_empty_working_set_is_refused(self):
        empty = Rubric.objects.create(
            organisation=self.org, name="Empty", applies_to=Rubric.AppliesTo.ORGANIZATION
        )
        with self.assertRaises(CannotPublish):
            self.go(empty)
        self.assertEqual(RubricVersion.objects.count(), 0)

    def test_publishing_twice_with_no_edits_is_refused(self):
        rubric = self.rubric()
        self.go(rubric)
        with self.assertRaises(CannotPublish):
            self.go(rubric)
        self.assertEqual(rubric.versions.count(), 1)

    def test_a_moved_band_alone_is_enough_to_publish(self):
        # Nothing about any score changes, only what the scores are called —
        # which is exactly why the cutoffs are versioned.
        rubric = self.rubric()
        self.go(rubric)
        rubric.band_good_min = Decimal("8.0")
        rubric.save(update_fields=["band_good_min"])
        version, *_ = self.go(rubric)
        self.assertEqual(version.number, 2)

    def test_a_changed_threshold_alone_is_enough(self):
        rubric = self.rubric(components=(("customer_touch", "4.0"),))
        self.go(rubric)
        rubric.components.update(settings={"horizon_days": 30})
        version, *_ = self.go(rubric)
        self.assertEqual(version.number, 2)


class RescoringTests(PublishFixture):
    def test_it_recomputes_the_records_it_governs(self):
        pizza = self.customer("Pizza Hut", pulse=5, score="3.0")
        taco = self.customer("Taco Bell", pulse=1, score="9.0")
        _version, recomputed, _kept, _moved = self.go(self.rubric())
        self.assertEqual(recomputed, 2)
        pizza.refresh_from_db()
        taco.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("10.0"))
        self.assertEqual(taco.health_score, Decimal("0.0"))

    def test_an_override_is_never_overwritten(self):
        pinned = self.customer("Pinned", pulse=1, score="9.0", health_score_override=Decimal("9.0"))
        _version, recomputed, kept, _moved = self.go(self.rubric())
        self.assertEqual(kept, 1)
        self.assertEqual(recomputed, 0)
        pinned.refresh_from_db()
        self.assertEqual(pinned.health_score, Decimal("9.0"))

    def test_a_record_with_nothing_to_measure_keeps_the_score_it_has(self):
        # Not dropped to zero for having an empty CRM row — the rule
        # Customer.recalculate_health has always followed.
        blank = self.customer("Blank", pulse=None, score="6.0")
        _version, recomputed, _kept, _moved = self.go(self.rubric())
        self.assertEqual(recomputed, 0)
        blank.refresh_from_db()
        self.assertEqual(blank.health_score, Decimal("6.0"))

    def test_a_record_already_at_the_right_score_is_not_rewritten(self):
        self.customer("Steady", pulse=3, score="5.0")
        _version, recomputed, _kept, _moved = self.go(self.rubric())
        self.assertEqual(recomputed, 0)

    def test_an_archived_or_churned_record_is_rescored_too(self):
        # Off the book is not out of the rubric's reach: the record still
        # resolves to it, so its breakdown already names the new version. Left
        # alone, the stored score would disagree with that line until tonight.
        gone = self.customer("Archived", pulse=5, score="2.0", is_archived=True)
        left = self.customer(
            "Churned", pulse=5, score="2.0", churn_date=self.today - timedelta(days=1)
        )
        _version, recomputed, _kept, _moved = self.go(self.rubric())
        self.assertEqual(recomputed, 2)
        gone.refresh_from_db()
        left.refresh_from_db()
        self.assertEqual(gone.health_score, Decimal("10.0"))
        self.assertEqual(left.health_score, Decimal("10.0"))

    def test_the_score_agrees_with_the_version_it_is_labelled_with(self):
        gone = self.customer("Archived", pulse=4, score="2.0", is_archived=True)
        live = self.customer("Live", pulse=4, score="2.0")
        version, _recomputed, _kept, _moved = self.go(self.rubric())
        for record in (gone, live):
            record = Customer.objects.get(pk=record.pk)
            self.assertEqual(record.resolved_rubric_version, version)
            self.assertEqual(record.health_score, score_from(record.health_breakdown))

    def test_an_archived_record_a_segment_rubric_claims_is_not_the_defaults(self):
        pizza = self.customer("Pizza Hut", pulse=5, score="1.0", is_archived=True)
        segment = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="Enterprise",
            kind=Segment.Kind.CUSTOMER,
            rules={"match": "all", "conditions": []},
            pinned_ids=[pizza.pk],
        )
        self.go(self.rubric("Enterprise", segment=segment, priority=10))
        Customer.objects.filter(pk=pizza.pk).update(health_score=Decimal("1.0"))
        self.go(self.rubric())
        pizza.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("1.0"))

    def test_another_tenants_records_are_never_touched(self):
        theirs = Customer.objects.create(
            organisation=self.other_org,
            name="Globex Corp",
            health_score=Decimal("2.0"),
            ai_pulse_value=5,
        )
        self.go(self.rubric())
        theirs.refresh_from_db()
        self.assertEqual(theirs.health_score, Decimal("2.0"))

    def test_a_segment_rubric_rescores_its_members_only(self):
        pizza = self.customer("Pizza Hut", pulse=5, score="1.0")
        taco = self.customer("Taco Bell", pulse=5, score="1.0")
        segment = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="Enterprise",
            kind=Segment.Kind.CUSTOMER,
            rules={"match": "all", "conditions": []},
            pinned_ids=[pizza.pk],
        )
        self.go(self.rubric("Enterprise", segment=segment, priority=10))
        pizza.refresh_from_db()
        taco.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("10.0"))
        self.assertEqual(taco.health_score, Decimal("1.0"))


class HistoryIsUntouchedTests(PublishFixture):
    def test_no_snapshot_is_created(self):
        self.customer("Pizza Hut", pulse=5, score="3.0")
        self.go(self.rubric())
        self.assertEqual(HealthSnapshot.objects.count(), 0)

    def test_an_existing_snapshot_is_not_rewritten(self):
        pizza = self.customer("Pizza Hut", pulse=5, score="3.0")
        snapshot = HealthSnapshot.objects.create(
            customer=pizza,
            captured_on=self.today - timedelta(days=30),
            health_score=Decimal("3.0"),
        )
        self.go(self.rubric())
        snapshot.refresh_from_db()
        # The past said 3.0 and still does, though today's number is now 10.0.
        self.assertEqual(snapshot.health_score, Decimal("3.0"))
        pizza.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("10.0"))


class AuditTests(PublishFixture):
    def event(self):
        return AuditEvent.objects.get(action="health_rubric.published")

    def publish_via_api(self, rubric, **body):
        return self.client.post(f"/api/v1/health/rubrics/{rubric.pk}/publish/", body, format="json")

    def test_it_names_the_rubric_and_the_version(self):
        rubric = self.rubric()
        self.publish_via_api(rubric)
        metadata = self.event().metadata
        self.assertEqual(metadata["rubric_id"], rubric.pk)
        self.assertEqual(metadata["version"], 1)

    def test_it_says_which_keys_moved(self):
        rubric = self.rubric(components=(("ai_pulse", "2.0"), ("customer_touch", "4.0")))
        self.publish_via_api(rubric)
        rubric.components.filter(key="customer_touch").delete()
        rubric.components.filter(key="ai_pulse").update(weight=Decimal("5.0"))
        RubricComponent.objects.create(rubric=rubric, key="nps", weight=Decimal("1.0"))
        self.publish_via_api(rubric)
        metadata = AuditEvent.objects.filter(action="health_rubric.published").latest("id").metadata
        self.assertEqual(metadata["components_added"], ["nps"])
        self.assertEqual(metadata["components_removed"], ["customer_touch"])
        self.assertEqual(metadata["components_reweighted"], ["ai_pulse"])

    def test_a_changed_threshold_counts_as_a_reweight(self):
        rubric = self.rubric(components=(("customer_touch", "4.0"),))
        self.publish_via_api(rubric)
        rubric.components.update(settings={"horizon_days": 30})
        self.publish_via_api(rubric)
        metadata = AuditEvent.objects.filter(action="health_rubric.published").latest("id").metadata
        self.assertEqual(metadata["components_reweighted"], ["customer_touch"])

    def test_it_carries_nothing_about_any_customer(self):
        # Asserted as an exact key set rather than by hunting for the
        # customer's id among the values: in a fresh test database a pk of 1
        # collides with a version number of 1, so a value-matching test fails
        # on a coincidence and would pass on a real leak with bigger ids. The
        # allow-list cannot be fooled either way.
        pizza = self.customer("Pizza Hut", pulse=5, score="3.0")
        self.publish_via_api(self.rubric())
        event = self.event()
        self.assertEqual(
            set(event.metadata),
            {
                "rubric_id",
                "version",
                "recomputed",
                "overrides_kept",
                "components_added",
                "components_removed",
                "components_reweighted",
            },
        )
        self.assertNotIn(pizza.name, repr(event.metadata))
        self.assertNotIn(pizza.name, event.target_repr or "")
        # The only id in there is the rubric's, and the key lists are catalogue
        # keys — neither can name a record.
        self.assertEqual(event.metadata["rubric_id"], Rubric.objects.get().pk)
        for key in ("components_added", "components_removed", "components_reweighted"):
            for entry in event.metadata[key]:
                self.assertIn(entry, catalogue.BY_KEY)

    def test_the_counts_it_does_carry_identify_nobody(self):
        self.customer("Pizza Hut", pulse=5, score="3.0")
        self.customer("Pinned", pulse=1, health_score_override=Decimal("9.0"))
        self.publish_via_api(self.rubric())
        metadata = self.event().metadata
        self.assertEqual(metadata["recomputed"], 1)
        self.assertEqual(metadata["overrides_kept"], 1)

    def test_a_refused_publish_writes_no_audit_row(self):
        rubric = self.rubric()
        self.publish_via_api(rubric)
        self.publish_via_api(rubric)
        self.assertEqual(AuditEvent.objects.filter(action="health_rubric.published").count(), 1)


class PublishEndpointTests(PublishFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/publish/"

    def test_it_answers_the_contracts_shape(self):
        self.customer("Pizza Hut", pulse=5, score="3.0")
        self.customer("Pinned", pulse=1, health_score_override=Decimal("9.0"))
        response = self.client.post(self.url(self.rubric()), {"note": "Pulse up"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), {"version", "recomputed", "overrides_kept"})
        self.assertEqual(
            set(response.data["version"]), {"number", "published_at", "published_by", "note"}
        )
        self.assertEqual(response.data["version"]["number"], 1)
        self.assertEqual(response.data["version"]["published_by"], "Alice Admin")
        self.assertEqual(response.data["version"]["note"], "Pulse up")
        self.assertEqual(response.data["recomputed"], 1)
        self.assertEqual(response.data["overrides_kept"], 1)

    def test_an_archived_record_reads_back_rescored(self):
        # The detail view still opens an archived record by id, so what it
        # shows after a publish is the score and the version, agreeing.
        gone = self.customer("Archived", pulse=5, score="2.0", is_archived=True)
        response = self.client.post(self.url(self.rubric()), {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["recomputed"], 1)
        row = self.client.get(f"/api/v1/customers/{gone.pk}/").data
        self.assertEqual(row["health_score"], "10.0")
        self.assertEqual(row["health_rubric"]["version"], 1)

    def test_the_note_is_optional(self):
        self.assertEqual(self.client.post(self.url(self.rubric())).status_code, 200)

    def test_an_overlong_note_is_a_400(self):
        response = self.client.post(self.url(self.rubric()), {"note": "x" * 501}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(RubricVersion.objects.count(), 0)

    def test_nothing_to_publish_is_a_400_with_a_sentence(self):
        rubric = self.rubric()
        self.client.post(self.url(rubric))
        response = self.client.post(self.url(rubric))
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.data)

    def test_an_empty_working_set_is_a_400(self):
        empty = Rubric.objects.create(
            organisation=self.org, name="Empty", applies_to=Rubric.AppliesTo.ORGANIZATION
        )
        response = self.client.post(self.url(empty))
        self.assertEqual(response.status_code, 400)

    def test_a_csm_cannot_publish(self):
        rubric = self.rubric()
        self.client.force_authenticate(self.csm)
        self.assertEqual(self.client.post(self.url(rubric)).status_code, 403)
        self.assertEqual(RubricVersion.objects.count(), 0)

    def test_another_tenants_rubric_is_a_404(self):
        theirs = Rubric.objects.create(
            organisation=self.other_org,
            name="Globex default",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
        )
        self.assertEqual(self.client.post(self.url(theirs)).status_code, 404)

    def test_an_archived_rubric_cannot_be_published(self):
        rubric = self.rubric("Enterprise", priority=5)
        rubric.segment = Segment.objects.create(
            organisation=self.org, owner=self.admin, name="E", kind=Segment.Kind.CUSTOMER
        )
        rubric.is_archived = True
        rubric.save(update_fields=["segment", "is_archived"])
        self.assertEqual(self.client.post(self.url(rubric)).status_code, 404)

    def test_the_version_shows_up_in_the_history_afterwards(self):
        rubric = self.rubric()
        self.client.post(self.url(rubric), {"note": "First"}, format="json")
        history = self.client.get(f"/api/v1/health/rubrics/{rubric.pk}/versions/").data
        self.assertEqual(history["count"], 1)
        self.assertEqual(history["results"][0]["note"], "First")
        self.assertEqual(history["results"][0]["components"][0]["key"], "ai_pulse")
