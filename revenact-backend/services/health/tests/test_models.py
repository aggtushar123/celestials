"""The four tables and the rules the database itself enforces.

Every constraint here exists because the alternative is a rubric nobody can
explain: two defaults, two segment rubrics claiming the same rank, a Good band
below the Average band, a component weighted zero. Each is tested through the
database rather than through a serializer, because a serializer is one way in
and a data migration or a shell is another.
"""

from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase

from services.accounts.models import Organisation, User
from services.health.models import (
    Rubric,
    RubricComponent,
    RubricVersion,
    RubricVersionComponent,
    signature_of,
)
from services.segments.models import Segment


class RubricFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        cls.other_org = Organisation.objects.create(name="Globex", currency="USD")
        cls.admin = User.objects.create_user(
            email="alice@acme.io",
            password="supersecret1",
            name="Alice Admin",
            organisation=cls.org,
            role=User.Role.ADMIN,
            function=User.Function.LEADERSHIP,
        )
        cls.enterprise = Segment.objects.create(
            organisation=cls.org,
            owner=cls.admin,
            name="Enterprise",
            kind=Segment.Kind.CUSTOMER,
        )
        cls.smb = Segment.objects.create(
            organisation=cls.org, owner=cls.admin, name="SMB", kind=Segment.Kind.CUSTOMER
        )

    def default_rubric(self, organisation=None, applies_to=Rubric.AppliesTo.ORGANIZATION, **extra):
        return Rubric.objects.create(
            organisation=organisation or self.org,
            name="Alfred default",
            applies_to=applies_to,
            **extra,
        )

    def segment_rubric(self, segment, priority, **extra):
        return Rubric.objects.create(
            organisation=self.org,
            name=f"{segment.name} rubric",
            segment=segment,
            priority=priority,
            **extra,
        )


class OneDefaultTests(RubricFixture):
    def test_a_tenant_may_have_one_default_per_record_type(self):
        self.default_rubric()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.default_rubric()

    def test_the_other_record_type_has_its_own_default(self):
        self.default_rubric()
        self.default_rubric(applies_to=Rubric.AppliesTo.ACCOUNT)
        self.assertEqual(Rubric.objects.filter(organisation=self.org).count(), 2)

    def test_another_tenant_is_unaffected(self):
        self.default_rubric()
        self.default_rubric(organisation=self.other_org)
        self.assertEqual(Rubric.objects.count(), 2)

    def test_archiving_frees_the_slot(self):
        first = self.default_rubric()
        first.is_archived = True
        first.save(update_fields=["is_archived"])
        self.default_rubric()
        self.assertEqual(Rubric.objects.filter(is_archived=False).count(), 1)

    def test_a_segment_rubric_is_not_a_default(self):
        self.default_rubric()
        self.segment_rubric(self.enterprise, priority=10)
        self.assertEqual(Rubric.objects.filter(organisation=self.org).count(), 2)


class PriorityIsATotalOrderTests(RubricFixture):
    """HR-10 says ties break on an explicit integer and never on an id.

    That is only true if two live segment rubrics cannot hold the same rank,
    so the database refuses it rather than leaving resolution to fall back on
    something nobody can see.
    """

    def test_two_live_segment_rubrics_cannot_share_a_priority(self):
        self.segment_rubric(self.enterprise, priority=10)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.segment_rubric(self.smb, priority=10)

    def test_distinct_priorities_are_fine(self):
        self.segment_rubric(self.enterprise, priority=10)
        self.segment_rubric(self.smb, priority=20)
        self.assertEqual(Rubric.objects.filter(segment__isnull=False).count(), 2)

    def test_archiving_frees_a_priority(self):
        first = self.segment_rubric(self.enterprise, priority=10)
        first.is_archived = True
        first.save(update_fields=["is_archived"])
        self.segment_rubric(self.smb, priority=10)
        self.assertEqual(Rubric.objects.filter(is_archived=False).count(), 1)

    def test_defaults_are_outside_the_rule(self):
        # Both default rubrics sit at priority 0 and neither is a segment
        # rubric, so the total order does not apply to them.
        self.default_rubric()
        self.default_rubric(applies_to=Rubric.AppliesTo.ACCOUNT)
        self.assertEqual(Rubric.objects.filter(priority=0).count(), 2)


class BandTests(RubricFixture):
    def test_good_must_sit_above_average(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.default_rubric(band_good_min=Decimal("4.0"), band_average_min=Decimal("7.0"))

    def test_equal_cutoffs_are_refused(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.default_rubric(band_good_min=Decimal("5.0"), band_average_min=Decimal("5.0"))

    def test_the_shipped_defaults_are_todays(self):
        rubric = self.default_rubric()
        self.assertEqual(rubric.band_good_min, Decimal("7.0"))
        self.assertEqual(rubric.band_average_min, Decimal("4.0"))


class ComponentTests(RubricFixture):
    def setUp(self):
        self.rubric = self.default_rubric()

    def component(self, key="customer_touch", weight="4.0", **extra):
        return RubricComponent.objects.create(
            rubric=self.rubric, key=key, weight=Decimal(weight), **extra
        )

    def test_a_key_appears_once_per_rubric(self):
        self.component()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.component()

    def test_the_same_key_may_appear_in_another_rubric(self):
        self.component()
        other = self.segment_rubric(self.enterprise, priority=10)
        RubricComponent.objects.create(rubric=other, key="customer_touch", weight=Decimal("1.0"))
        self.assertEqual(RubricComponent.objects.filter(key="customer_touch").count(), 2)

    def test_a_weight_must_be_positive(self):
        for weight in ("0", "-1.5"):
            with self.subTest(weight=weight):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.component(key=f"k{weight}", weight=weight)

    def test_components_read_in_position_order(self):
        self.component(key="support_tickets", weight="0.5", position=4)
        self.component(key="customer_touch", weight="4.0", position=0)
        self.assertEqual(
            [component.key for component in self.rubric.components.all()],
            ["customer_touch", "support_tickets"],
        )

    def test_when_missing_defaults_to_todays_behaviour(self):
        self.assertEqual(self.component().when_missing, "exclude")


class StatusTests(RubricFixture):
    def setUp(self):
        self.rubric = self.default_rubric()

    def test_a_rubric_with_no_version_is_a_draft(self):
        self.assertEqual(self.rubric.status, "draft")
        self.assertIsNone(self.rubric.latest_version)

    def test_publishing_makes_it_published(self):
        RubricVersion.objects.create(
            rubric=self.rubric,
            number=1,
            band_good_min=self.rubric.band_good_min,
            band_average_min=self.rubric.band_average_min,
        )
        self.assertEqual(self.rubric.status, "published")

    def test_latest_version_is_the_highest_number(self):
        for number in (1, 2, 3):
            RubricVersion.objects.create(
                rubric=self.rubric,
                number=number,
                band_good_min=Decimal("7.0"),
                band_average_min=Decimal("4.0"),
            )
        self.assertEqual(self.rubric.latest_version.number, 3)

    def test_a_version_number_appears_once(self):
        RubricVersion.objects.create(
            rubric=self.rubric,
            number=1,
            band_good_min=Decimal("7.0"),
            band_average_min=Decimal("4.0"),
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            RubricVersion.objects.create(
                rubric=self.rubric,
                number=1,
                band_good_min=Decimal("7.0"),
                band_average_min=Decimal("4.0"),
            )


class UnpublishedChangesTests(RubricFixture):
    def setUp(self):
        self.rubric = self.default_rubric()
        RubricComponent.objects.create(
            rubric=self.rubric,
            key="customer_touch",
            weight=Decimal("4.0"),
            settings={"horizon_days": 90},
        )

    def publish(self, weight="4.0", settings=None, **bands):
        version = RubricVersion.objects.create(
            rubric=self.rubric,
            number=(self.rubric.versions.count() + 1),
            band_good_min=bands.get("band_good_min", self.rubric.band_good_min),
            band_average_min=bands.get("band_average_min", self.rubric.band_average_min),
        )
        RubricVersionComponent.objects.create(
            version=version,
            key="customer_touch",
            weight=Decimal(weight),
            settings=settings if settings is not None else {"horizon_days": 90},
        )
        return version

    def test_a_draft_has_everything_unpublished(self):
        self.assertTrue(self.rubric.has_unpublished_changes())

    def test_a_matching_version_means_nothing_is_pending(self):
        self.publish()
        self.assertFalse(self.rubric.has_unpublished_changes())

    def test_a_changed_weight_is_pending(self):
        self.publish(weight="3.0")
        self.assertTrue(self.rubric.has_unpublished_changes())

    def test_a_changed_threshold_is_pending(self):
        self.publish(settings={"horizon_days": 120})
        self.assertTrue(self.rubric.has_unpublished_changes())

    def test_a_moved_band_is_pending(self):
        self.publish(band_good_min=Decimal("8.0"))
        self.assertTrue(self.rubric.has_unpublished_changes())

    def test_a_removed_component_is_pending(self):
        self.publish()
        self.rubric.components.all().delete()
        self.assertTrue(self.rubric.has_unpublished_changes())

    def test_trailing_zeros_are_not_a_change(self):
        # The database may hand back 4.00 where 4.0 went in; that is the same
        # weight and must not read as an unpublished edit.
        self.publish(weight="4.00")
        self.assertFalse(self.rubric.has_unpublished_changes())


class SignatureTests(TestCase):
    """`signature_of` is what tells an edit from a re-save."""

    def component(self, key, weight, when_missing="exclude", settings=None):
        return RubricComponent(
            key=key,
            weight=Decimal(weight),
            when_missing=when_missing,
            settings=settings or {},
        )

    def test_order_does_not_matter(self):
        one = [self.component("a", "1.0"), self.component("b", "2.0")]
        two = [self.component("b", "2.0"), self.component("a", "1.0")]
        self.assertEqual(signature_of(one), signature_of(two))

    def test_settings_key_order_does_not_matter(self):
        one = [self.component("a", "1.0", settings={"x": 1, "y": 2})]
        two = [self.component("a", "1.0", settings={"y": 2, "x": 1})]
        self.assertEqual(signature_of(one), signature_of(two))

    def test_a_different_policy_is_a_different_signature(self):
        one = [self.component("a", "1.0", when_missing="exclude")]
        two = [self.component("a", "1.0", when_missing="zero")]
        self.assertNotEqual(signature_of(one), signature_of(two))

    def test_an_empty_set_has_a_signature(self):
        self.assertEqual(signature_of([]), ())
