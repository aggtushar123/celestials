"""Integration tier: the rubric endpoints through the real stack.

Shapes are asserted against the contract
(`docs/superpowers/plans/2026-10-27-health-rubric-api.md`) field for field, not
against `payloads.py` — a test that reads the code it is testing proves only
that the code is consistent with itself.

Two things this file exists to pin above all:

* **Reads are open, writes are not** (HRA-2). A CSM gets 200 on every read and
  403 on every write. That is the half of Task 3's capability that could not be
  proved until the views existed.
* **Another tenant's rubric is a 404, not a 403.** A 403 confirms the id
  exists, which is the thing the tenant boundary is meant to hide.
"""

from decimal import Decimal

from rest_framework.test import APITestCase

from services.accounts.models import Organisation, User
from services.health.models import Rubric, RubricComponent, RubricVersion
from services.segments.models import Segment


class RubricAPIFixture(APITestCase):
    @classmethod
    def setUpTestData(cls):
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
        cls.other_org.ensure_system_roles()
        cls.stranger = User.objects.create_user(
            email="gus@globex.io",
            password="supersecret1",
            name="Gus Globex",
            organisation=cls.other_org,
            role=User.Role.ADMIN,
        )
        cls.enterprise = Segment.objects.create(
            organisation=cls.org,
            owner=cls.admin,
            name="Enterprise",
            kind=Segment.Kind.CUSTOMER,
        )

    def setUp(self):
        self.client.force_authenticate(self.admin)

    def as_csm(self):
        self.client.force_authenticate(self.csm)

    def as_stranger(self):
        self.client.force_authenticate(self.stranger)

    def make_rubric(self, name="Alfred default", *, organisation=None, **extra):
        extra.setdefault("applies_to", Rubric.AppliesTo.ORGANIZATION)
        return Rubric.objects.create(organisation=organisation or self.org, name=name, **extra)

    def publish(self, rubric, **extra):
        version = RubricVersion.objects.create(
            rubric=rubric,
            number=rubric.versions.count() + 1,
            band_good_min=rubric.band_good_min,
            band_average_min=rubric.band_average_min,
            published_by=self.admin,
            **extra,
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


class CatalogueTests(RubricAPIFixture):
    url = "/api/v1/health/catalogue/"

    def test_it_lists_every_entry_with_the_contracts_fields(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.data["components"] if r["key"] == "customer_touch")
        self.assertEqual(
            set(row),
            {
                "key",
                "label",
                "description",
                "applies_to",
                "default_weight",
                "default_enabled",
                "available",
                "unavailable_reason",
                "settings",
            },
        )
        self.assertEqual(row["label"], "Customer Touch")
        self.assertEqual(row["default_weight"], "4.0")
        self.assertTrue(row["default_enabled"])
        self.assertEqual(row["applies_to"], ["organization", "account"])

    def test_a_settings_field_carries_its_bounds(self):
        response = self.client.get(self.url)
        row = next(r for r in response.data["components"] if r["key"] == "customer_touch")
        self.assertEqual(
            row["settings"],
            [
                {
                    "key": "horizon_days",
                    "label": "Days to zero",
                    "type": "integer",
                    "default": 90,
                    "min": 7,
                    "max": 730,
                }
            ],
        )

    def test_ces_is_present_and_disabled_with_its_reason(self):
        # Rendered disabled rather than hidden, so the undecided question is
        # visible rather than forgotten (spec 13.1).
        response = self.client.get(self.url)
        ces = next(r for r in response.data["components"] if r["key"] == "ces")
        self.assertFalse(ces["available"])
        self.assertEqual(ces["unavailable_reason"], "Polarity not yet confirmed")

    def test_a_csm_may_read_it(self):
        self.as_csm()
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_it_can_be_narrowed_to_a_record_type(self):
        response = self.client.get(self.url, {"applies_to": "account"})
        keys = {row["key"] for row in response.data["components"]}
        self.assertNotIn("licence_utilization", keys)
        self.assertIn("customer_touch", keys)

    def test_a_nonsense_record_type_is_a_400(self):
        response = self.client.get(self.url, {"applies_to": "planets"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("applies_to", response.data)

    def test_it_needs_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url).status_code, 401)


class RubricListTests(RubricAPIFixture):
    url = "/api/v1/health/rubrics/"

    def test_the_row_carries_the_contracts_fields(self):
        rubric = self.make_rubric()
        self.publish(rubric)
        row = self.client.get(self.url).data["results"][0]
        self.assertEqual(
            set(row),
            {
                "id",
                "name",
                "applies_to",
                "segment",
                "priority",
                "is_default",
                "is_archived",
                "status",
                "latest_version",
                "has_unpublished_changes",
                "bands",
            },
        )
        self.assertEqual(row["id"], rubric.pk)
        self.assertIsNone(row["segment"])
        self.assertTrue(row["is_default"])
        self.assertEqual(row["status"], "published")
        self.assertEqual(row["bands"], {"good_min": "7.0", "average_min": "4.0"})
        self.assertEqual(row["latest_version"]["number"], 1)
        self.assertEqual(row["latest_version"]["published_by"], "Alice Admin")

    def test_a_segment_rubric_names_its_segment(self):
        self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        row = next(r for r in self.client.get(self.url).data["results"] if not r["is_default"])
        self.assertEqual(row["segment"], {"id": self.enterprise.pk, "name": "Enterprise"})
        self.assertEqual(row["priority"], 10)

    def test_a_draft_says_so_and_has_everything_pending(self):
        self.make_rubric()
        row = self.client.get(self.url).data["results"][0]
        self.assertEqual(row["status"], "draft")
        self.assertIsNone(row["latest_version"])
        self.assertTrue(row["has_unpublished_changes"])

    def test_a_published_rubric_with_no_edits_has_nothing_pending(self):
        rubric = self.make_rubric()
        RubricComponent.objects.create(rubric=rubric, key="ai_pulse", weight=Decimal("2.0"))
        self.publish(rubric)
        row = self.client.get(self.url).data["results"][0]
        self.assertFalse(row["has_unpublished_changes"])

    def test_an_edit_after_publishing_is_pending(self):
        rubric = self.make_rubric()
        RubricComponent.objects.create(rubric=rubric, key="ai_pulse", weight=Decimal("2.0"))
        self.publish(rubric)
        rubric.components.update(weight=Decimal("3.0"))
        row = self.client.get(self.url).data["results"][0]
        self.assertTrue(row["has_unpublished_changes"])

    def test_the_default_comes_first_then_priority_descending(self):
        self.make_rubric("Alfred default")
        self.make_rubric("Low", segment=self.enterprise, priority=1)
        smb = Segment.objects.create(
            organisation=self.org, owner=self.admin, name="SMB", kind=Segment.Kind.CUSTOMER
        )
        self.make_rubric("High", segment=smb, priority=99)
        names = [row["name"] for row in self.client.get(self.url).data["results"]]
        self.assertEqual(names, ["Alfred default", "High", "Low"])

    def test_archived_rubrics_are_hidden_unless_asked_for(self):
        self.make_rubric("Alfred default")
        gone = self.make_rubric("Retired", segment=self.enterprise, priority=3)
        gone.is_archived = True
        gone.save(update_fields=["is_archived"])
        self.assertEqual(self.client.get(self.url).data["count"], 1)
        self.assertEqual(self.client.get(self.url, {"include_archived": "true"}).data["count"], 2)

    def test_another_tenants_rubrics_are_not_listed(self):
        self.make_rubric("Globex default", organisation=self.other_org)
        self.assertEqual(self.client.get(self.url).data["count"], 0)

    def test_it_can_be_narrowed_to_a_record_type(self):
        self.make_rubric("Alfred default")
        self.make_rubric("Accounts", applies_to=Rubric.AppliesTo.ACCOUNT)
        response = self.client.get(self.url, {"applies_to": "organization"})
        self.assertEqual(response.data["count"], 1)

    def test_a_csm_may_read_the_list(self):
        self.make_rubric()
        self.as_csm()
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_the_page_cost_does_not_grow_with_the_rubrics(self):
        # Four queries whatever the count: the rubrics, their working
        # components, their newest versions, and the frozen components of
        # those. Reading `status` and `has_unpublished_changes` off each model
        # row instead would be three more per rubric, which is the regression
        # this pins — one published rubric and four cost the same.
        self.publish_one("Alfred default")
        with self.assertNumQueries(4):
            self.client.get(self.url)
        for index, name in enumerate(("A", "B", "C")):
            segment = Segment.objects.create(
                organisation=self.org,
                owner=self.admin,
                name=name,
                kind=Segment.Kind.CUSTOMER,
            )
            self.publish_one(name, segment=segment, priority=index + 1)
        with self.assertNumQueries(4):
            response = self.client.get(self.url)
        self.assertEqual(response.data["count"], 4)

    def publish_one(self, name, **extra):
        rubric = self.make_rubric(name, **extra)
        RubricComponent.objects.create(rubric=rubric, key="ai_pulse", weight=Decimal("2.0"))
        self.publish(rubric)
        return rubric

    def test_a_draft_only_list_costs_three(self):
        # No versions, so the frozen-component query is not run at all.
        self.make_rubric("Alfred default")
        with self.assertNumQueries(3):
            self.client.get(self.url)


class RubricCreateTests(RubricAPIFixture):
    url = "/api/v1/health/rubrics/"

    def test_it_creates_a_draft_seeded_with_todays_rubric(self):
        response = self.client.post(
            self.url, {"name": "Alfred default", "applies_to": "organization"}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["status"], "draft")
        keys = [row["key"] for row in response.data["components"]]
        self.assertEqual(
            keys,
            [
                "customer_touch",
                "ai_pulse",
                "licence_utilization",
                "adoption",
                "support_tickets",
            ],
        )
        self.assertEqual(sum(Decimal(row["weight"]) for row in response.data["components"]), 10)

    def test_the_seeded_shares_add_up_to_a_hundred(self):
        response = self.client.post(
            self.url, {"name": "Default", "applies_to": "organization"}, format="json"
        )
        self.assertEqual(sum(row["share"] for row in response.data["components"]), 100.0)

    def test_a_segment_rubric_can_be_created(self):
        response = self.client.post(
            self.url,
            {
                "name": "Enterprise",
                "applies_to": "organization",
                "segment": self.enterprise.pk,
                "priority": 10,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["segment"]["name"], "Enterprise")
        self.assertFalse(response.data["is_default"])

    def test_an_account_scorecard_starts_on_the_account_default_as_a_draft(self):
        response = self.client.post(
            self.url, {"name": "Accounts", "applies_to": "account"}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["applies_to"], "account")
        self.assertEqual(response.data["status"], "draft")
        self.assertEqual(
            [row["key"] for row in response.data["components"]],
            [
                "customer_touch",
                "ai_pulse",
                "support_tickets",
                "csm_pulse",
                "nps",
                "csat",
                "renewal_proximity",
            ],
        )

    def test_a_second_default_is_refused_rather_than_a_500(self):
        self.make_rubric("Alfred default")
        response = self.client.post(
            self.url, {"name": "Another default", "applies_to": "organization"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("segment", response.data)

    def test_a_taken_priority_is_refused_rather_than_a_500(self):
        self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        smb = Segment.objects.create(
            organisation=self.org, owner=self.admin, name="SMB", kind=Segment.Kind.CUSTOMER
        )
        response = self.client.post(
            self.url,
            {
                "name": "SMB",
                "applies_to": "organization",
                "segment": smb.pk,
                "priority": 10,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("priority", response.data)

    def test_another_tenants_segment_reads_as_an_unknown_id(self):
        theirs = Segment.objects.create(
            organisation=self.other_org,
            owner=self.stranger,
            name="Theirs",
            kind=Segment.Kind.CUSTOMER,
        )
        response = self.client.post(
            self.url,
            {"name": "Sneaky", "applies_to": "organization", "segment": theirs.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("segment", response.data)

    def test_an_account_segment_cannot_score_organizations(self):
        accounts = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="Big accounts",
            kind=Segment.Kind.ACCOUNT,
        )
        response = self.client.post(
            self.url,
            {"name": "Mismatch", "applies_to": "organization", "segment": accounts.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("segment", response.data)

    def test_a_segment_that_reads_health_is_refused(self):
        # HRA-10: the rubric would decide how to score a record from the score
        # it is about to produce.
        circular = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="Poor health",
            kind=Segment.Kind.CUSTOMER,
            rules={
                "match": "all",
                "conditions": [{"field": "health_score", "op": "lt", "value": 4}],
            },
        )
        response = self.client.post(
            self.url,
            {"name": "Circular", "applies_to": "organization", "segment": circular.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("segment", response.data)

    def test_a_segment_reading_the_health_band_is_refused_too(self):
        circular = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="Poor band",
            kind=Segment.Kind.CUSTOMER,
            rules={
                "match": "all",
                "conditions": [{"field": "health_category", "op": "is", "value": "poor"}],
            },
        )
        response = self.client.post(
            self.url,
            {"name": "Circular", "applies_to": "organization", "segment": circular.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_a_csm_cannot_create_one(self):
        self.as_csm()
        response = self.client.post(
            self.url, {"name": "Mine", "applies_to": "organization"}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Rubric.objects.count(), 0)


class RubricDetailTests(RubricAPIFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/"

    def test_the_detail_carries_the_working_definition(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        RubricComponent.objects.create(
            rubric=rubric,
            key="customer_touch",
            weight=Decimal("4.0"),
            settings={"horizon_days": 120},
            position=0,
        )
        RubricComponent.objects.create(
            rubric=rubric, key="nps", weight=Decimal("1.0"), when_missing="zero", position=1
        )
        response = self.client.get(self.url(rubric))
        self.assertEqual(response.status_code, 200)
        touch, nps = response.data["components"]
        self.assertEqual(
            set(touch),
            {
                "key",
                "label",
                "enabled",
                "weight",
                "share",
                "when_missing",
                "settings",
                "position",
            },
        )
        self.assertEqual(touch["settings"], {"horizon_days": 120})
        self.assertEqual(touch["share"], 80.0)
        self.assertEqual(nps["share"], 20.0)
        self.assertEqual(nps["when_missing"], "zero")
        self.assertEqual(nps["label"], "NPS")

    def test_a_retired_key_keeps_its_key_as_its_label(self):
        rubric = self.make_rubric()
        RubricComponent.objects.create(rubric=rubric, key="dropped", weight=Decimal("1.0"))
        row = self.client.get(self.url(rubric)).data["components"][0]
        self.assertEqual(row["label"], "dropped")

    def test_shares_are_not_forced_to_total_a_hundred(self):
        # Three equal components are 33.3 each; inventing a 33.4 would be a
        # number the admin did not configure.
        rubric = self.make_rubric()
        for index, key in enumerate(("customer_touch", "ai_pulse", "support_tickets")):
            RubricComponent.objects.create(
                rubric=rubric, key=key, weight=Decimal("1.0"), position=index
            )
        shares = [row["share"] for row in self.client.get(self.url(rubric)).data["components"]]
        self.assertEqual(shares, [33.3, 33.3, 33.3])

    def test_a_csm_may_read_it(self):
        rubric = self.make_rubric()
        self.as_csm()
        self.assertEqual(self.client.get(self.url(rubric)).status_code, 200)

    def test_another_tenants_rubric_is_a_404_not_a_403(self):
        theirs = self.make_rubric("Globex default", organisation=self.other_org)
        response = self.client.get(self.url(theirs))
        self.assertEqual(response.status_code, 404)

    def test_another_tenants_rubric_is_a_404_on_write_too(self):
        # 403 would mean "it exists but not for you", which is the thing the
        # tenant boundary is there to hide. The capability check passes — this
        # caller is an admin — and scoping still refuses.
        theirs = self.make_rubric("Globex default", organisation=self.other_org)
        response = self.client.patch(self.url(theirs), {"name": "Mine now"}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_a_missing_rubric_is_a_404(self):
        self.assertEqual(self.client.get("/api/v1/health/rubrics/999999/").status_code, 404)


class RubricPatchTests(RubricAPIFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/"

    def test_the_name_can_change(self):
        rubric = self.make_rubric()
        response = self.client.patch(self.url(rubric), {"name": "House rules"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["name"], "House rules")

    def test_the_bands_can_move(self):
        rubric = self.make_rubric()
        response = self.client.patch(
            self.url(rubric), {"bands": {"good_min": "8.0", "average_min": "5.0"}}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["bands"], {"good_min": "8.0", "average_min": "5.0"})

    def test_good_below_average_is_refused(self):
        rubric = self.make_rubric()
        response = self.client.patch(
            self.url(rubric), {"bands": {"good_min": "3.0", "average_min": "6.0"}}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_applies_to_is_immutable(self):
        rubric = self.make_rubric()
        response = self.client.patch(self.url(rubric), {"applies_to": "account"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("applies_to", response.data)
        rubric.refresh_from_db()
        self.assertEqual(rubric.applies_to, Rubric.AppliesTo.ORGANIZATION)

    def test_a_segment_rubric_cannot_become_the_default(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        response = self.client.patch(self.url(rubric), {"segment": None}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("segment", response.data)

    def test_a_priority_already_taken_is_refused(self):
        self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        smb = Segment.objects.create(
            organisation=self.org, owner=self.admin, name="SMB", kind=Segment.Kind.CUSTOMER
        )
        mine = self.make_rubric("SMB", segment=smb, priority=20)
        response = self.client.patch(self.url(mine), {"priority": 10}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_keeping_its_own_priority_is_not_a_clash_with_itself(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        response = self.client.patch(self.url(rubric), {"name": "Renamed"}, format="json")
        self.assertEqual(response.status_code, 200)

    def test_a_csm_cannot_patch(self):
        rubric = self.make_rubric()
        self.as_csm()
        response = self.client.patch(self.url(rubric), {"name": "Mine"}, format="json")
        self.assertEqual(response.status_code, 403)


class RubricComponentsTests(RubricAPIFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/components/"

    def setUp(self):
        super().setUp()
        self.rubric = self.make_rubric()
        RubricComponent.objects.create(rubric=self.rubric, key="adoption", weight=Decimal("9.0"))

    def put(self, components):
        return self.client.put(self.url(self.rubric), {"components": components}, format="json")

    def test_it_replaces_the_set_wholesale(self):
        response = self.put(
            [
                {"key": "customer_touch", "weight": "4.0", "settings": {"horizon_days": 120}},
                {"key": "csat", "weight": "2.0", "when_missing": "neutral"},
            ]
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["key"] for row in response.data["components"]], ["customer_touch", "csat"]
        )
        # The row that was there and is not in the body is gone, not kept.
        self.assertFalse(self.rubric.components.filter(key="adoption").exists())

    def test_it_answers_the_whole_rubric(self):
        response = self.put([{"key": "ai_pulse", "weight": "2.0"}])
        self.assertIn("bands", response.data)
        self.assertIn("has_unpublished_changes", response.data)

    def test_positions_default_to_the_order_sent(self):
        response = self.put(
            [{"key": "ai_pulse", "weight": "1.0"}, {"key": "customer_touch", "weight": "1.0"}]
        )
        self.assertEqual([row["position"] for row in response.data["components"]], [0, 1])

    def test_settings_are_filled_in_from_the_catalogue(self):
        response = self.put([{"key": "customer_touch", "weight": "1.0"}])
        self.assertEqual(response.data["components"][0]["settings"], {"horizon_days": 90})

    def test_an_unknown_key_is_a_400(self):
        response = self.put([{"key": "vibes", "weight": "1.0"}])
        self.assertEqual(response.status_code, 400)

    def test_a_repeated_key_is_a_400(self):
        response = self.put(
            [{"key": "ai_pulse", "weight": "1.0"}, {"key": "ai_pulse", "weight": "2.0"}]
        )
        self.assertEqual(response.status_code, 400)

    def test_a_key_that_cannot_score_this_record_type_is_a_400(self):
        accounts = self.make_rubric("Accounts", applies_to=Rubric.AppliesTo.ACCOUNT)
        response = self.client.put(
            self.url(accounts),
            {"components": [{"key": "licence_utilization", "weight": "1.0"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_a_zero_weight_is_a_400(self):
        response = self.put([{"key": "ai_pulse", "weight": "0"}])
        self.assertEqual(response.status_code, 400)

    def test_a_negative_weight_is_a_400(self):
        response = self.put([{"key": "ai_pulse", "weight": "-2.0"}])
        self.assertEqual(response.status_code, 400)

    def test_a_setting_outside_its_bounds_is_a_400(self):
        response = self.put(
            [{"key": "customer_touch", "weight": "1.0", "settings": {"horizon_days": 3}}]
        )
        self.assertEqual(response.status_code, 400)

    def test_an_unknown_setting_is_a_400(self):
        response = self.put([{"key": "customer_touch", "weight": "1.0", "settings": {"vibes": 3}}])
        self.assertEqual(response.status_code, 400)

    def test_an_empty_list_is_a_400(self):
        response = self.put([])
        self.assertEqual(response.status_code, 400)
        # The rubric is untouched, not emptied.
        self.assertTrue(self.rubric.components.exists())

    def test_ces_cannot_be_enabled_while_its_polarity_is_unconfirmed(self):
        response = self.put([{"key": "ces", "weight": "1.0"}])
        self.assertEqual(response.status_code, 400)

    def test_a_csm_cannot_replace_components(self):
        self.as_csm()
        response = self.put([{"key": "ai_pulse", "weight": "1.0"}])
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.rubric.components.filter(key="adoption").exists())

    def test_another_tenants_rubric_is_a_404(self):
        theirs = self.make_rubric("Globex", organisation=self.other_org)
        response = self.client.put(
            self.url(theirs), {"components": [{"key": "ai_pulse", "weight": "1.0"}]}, format="json"
        )
        self.assertEqual(response.status_code, 404)


class RubricDeleteTests(RubricAPIFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/"

    def test_it_archives_rather_than_deletes(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        response = self.client.delete(self.url(rubric))
        self.assertEqual(response.status_code, 204)
        rubric.refresh_from_db()
        self.assertTrue(rubric.is_archived)

    def test_the_tenant_default_cannot_be_archived(self):
        rubric = self.make_rubric()
        response = self.client.delete(self.url(rubric))
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.data)
        rubric.refresh_from_db()
        self.assertFalse(rubric.is_archived)

    def test_archiving_twice_is_not_an_error(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        self.client.delete(self.url(rubric))
        self.assertEqual(self.client.delete(self.url(rubric)).status_code, 204)

    def test_an_archived_rubric_is_still_readable_by_id(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        self.client.delete(self.url(rubric))
        self.assertEqual(self.client.get(self.url(rubric)).status_code, 200)

    def test_a_csm_cannot_archive(self):
        rubric = self.make_rubric("Enterprise", segment=self.enterprise, priority=10)
        self.as_csm()
        self.assertEqual(self.client.delete(self.url(rubric)).status_code, 403)


class RubricVersionsTests(RubricAPIFixture):
    def url(self, rubric):
        return f"/api/v1/health/rubrics/{rubric.pk}/versions/"

    def test_it_lists_the_history_newest_first_with_frozen_components(self):
        rubric = self.make_rubric()
        RubricComponent.objects.create(rubric=rubric, key="ai_pulse", weight=Decimal("2.0"))
        self.publish(rubric, note="First cut")
        rubric.components.update(weight=Decimal("3.0"))
        self.publish(rubric, note="Pulse up")

        response = self.client.get(self.url(rubric))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["number"] for row in response.data["results"]], [2, 1])
        newest = response.data["results"][0]
        self.assertEqual(
            set(newest),
            {"number", "published_at", "published_by", "note", "bands", "components"},
        )
        self.assertEqual(newest["note"], "Pulse up")
        self.assertEqual(newest["published_by"], "Alice Admin")
        self.assertEqual(newest["components"][0]["weight"], "3.00")
        self.assertEqual(response.data["results"][1]["components"][0]["weight"], "2.00")

    def test_a_draft_has_an_empty_history(self):
        rubric = self.make_rubric()
        self.assertEqual(self.client.get(self.url(rubric)).data["count"], 0)

    def test_a_csm_may_read_the_history(self):
        rubric = self.make_rubric()
        self.publish(rubric)
        self.as_csm()
        self.assertEqual(self.client.get(self.url(rubric)).status_code, 200)

    def test_another_tenants_history_is_a_404(self):
        theirs = self.make_rubric("Globex", organisation=self.other_org)
        self.assertEqual(self.client.get(self.url(theirs)).status_code, 404)
