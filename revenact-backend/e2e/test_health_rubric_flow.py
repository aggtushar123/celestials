"""End-to-end tier: real server, real HTTP, real test DB.

Acme decides renewals are what health should mean for their enterprise
accounts. Alice, an admin, finds the scorecard they already had, builds a
second one bound to a segment, weights it her way, previews what it would do to
the book, and publishes. A record inside the segment is scored by her new
scorecard while one outside keeps the default — and the one somebody pinned by
hand does not move at all. A night passes and the snapshots name the version
that scored them. Carl, a CSM, can read every bit of it and change none of it.

The point of this tier is the wiring, not the arithmetic: resolution, the
capability gate, the frozen copy, the stamp and the re-score are each tested in
isolation elsewhere, and this is the only place they run as one chain over a
real socket.
"""

from io import StringIO

from django.core.management import call_command
from django.test import LiveServerTestCase

from e2e.http import http_delete, http_get, http_patch, http_post, http_put


class HealthRubricFlowTests(LiveServerTestCase):
    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def add_user(self, admin, name, email, password):
        status, body = http_post(
            self.api("/auth/users/"),
            {"name": name, "email": email, "password": password},
            token=admin,
        )
        self.assertEqual(status, 201, body)
        status, body = http_post(self.api("/auth/login/"), {"email": email, "password": password})
        self.assertEqual(status, 200, body)
        return body["access"]

    def created(self, path, payload, token):
        status, body = http_post(self.api(path), payload, token=token)
        self.assertEqual(status, 201, body)
        return body

    def customer(self, token, **fields):
        return self.created("/customers/", fields, token)

    def row(self, token, customer_id):
        status, body = http_get(self.api(f"/customers/{customer_id}/"), token=token)
        self.assertEqual(status, 200, body)
        return body

    def test_full_flow(self):
        # 1. An organisation signs up. The seeding migration has already given
        #    it the scorecard it already had, published, so the settings page
        #    opens on something real rather than an empty state.
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Alice Admin",
                "email": "alice@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)
        admin = body["access"]
        carl = self.add_user(admin, "Carl CSM", "carl@acme.io", "csmpassword1")

        status, body = http_get(self.api("/health/rubrics/?applies_to=organization"), token=admin)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["count"], 1)
        default = body["results"][0]
        self.assertEqual(default["name"], "Alfred default")
        self.assertTrue(default["is_default"])
        self.assertEqual(default["status"], "published")
        self.assertFalse(default["has_unpublished_changes"])
        self.assertEqual(default["bands"], {"good_min": "7.0", "average_min": "4.0"})

        # 2. Three organisations. Initech and Globex both renew soon and have
        #    identical signals; Hooli is pinned by hand to a 9.
        initech = self.customer(
            admin, name="Initech", ai_pulse_value=2, total_active_seats=20,
            total_contracted_seats=100,
        )["id"]  # fmt: skip
        globex = self.customer(
            admin, name="Globex", ai_pulse_value=2, total_active_seats=20,
            total_contracted_seats=100,
        )["id"]  # fmt: skip
        hooli = self.customer(
            admin, name="Hooli", ai_pulse_value=2, total_active_seats=20,
            # The API's write field for a pinned score is `health_score`; it
            # lands on `health_score_override` (see HealthScoreField).
            total_contracted_seats=100, health_score="9.0",
        )["id"]  # fmt: skip
        # Carl's own, so step 10 can check what a CSM sees on a record they can
        # actually open. Outside the segment, so it changes no count below.
        carls_own = self.customer(carl, name="Carl's account", ai_pulse_value=3)["id"]

        # Every one of them is scored by the seeded default right now.
        before = self.row(admin, initech)
        self.assertEqual(before["health_rubric"]["name"], "Alfred default")
        self.assertEqual(before["health_rubric"]["version"], 1)
        self.assertEqual(
            [row["label"] for row in before["health_breakdown"]],
            [
                "Customer Touch",
                "AI Pulse",
                "Licence Utilization",
                "Aggregate Adoption Score",
                "Support Tickets Volume",
            ],
        )

        # 3. A segment holding Initech and Hooli, and a scorecard bound to it.
        # Rules that match nothing, so membership is exactly the two pins. An
        # empty `conditions` list is an empty Q, which matches *everything* —
        # and a rule on health itself is refused outright (HRA-10), since a
        # scorecard bound to it would depend on the score it produces.
        segment = self.created(
            "/segments/",
            {
                "name": "Enterprise",
                "kind": "customer",
                "rules": {
                    "match": "all",
                    "conditions": [{"field": "csat_score", "op": "lt", "value": 0}],
                },
            },
            admin,
        )
        status, body = http_patch(
            self.api(f"/segments/{segment['id']}/members/{initech}/"),
            {"state": "pinned"},
            token=admin,
        )
        self.assertEqual(status, 200, body)
        status, body = http_patch(
            self.api(f"/segments/{segment['id']}/members/{hooli}/"),
            {"state": "pinned"},
            token=admin,
        )
        self.assertEqual(status, 200, body)

        enterprise = self.created(
            "/health/rubrics/",
            {
                "name": "Enterprise",
                "applies_to": "organization",
                "segment": segment["id"],
                "priority": 10,
            },
            admin,
        )
        rubric_id = enterprise["id"]
        self.assertEqual(enterprise["status"], "draft")
        # Seeded with today's components so the editor opens on something that
        # works, not on an empty scorecard to assemble first.
        self.assertEqual(len(enterprise["components"]), 5)

        # 4. Alice weights it her way: seats are what matter here, and a
        #    missing pulse should count against the record rather than drop out.
        status, body = http_put(
            self.api(f"/health/rubrics/{rubric_id}/components/"),
            {
                "components": [
                    {
                        "key": "licence_utilization",
                        "weight": "8.0",
                        "when_missing": "exclude",
                    },
                    {"key": "ai_pulse", "weight": "2.0", "when_missing": "zero"},
                ]
            },
            token=admin,
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(
            [row["key"] for row in body["components"]], ["licence_utilization", "ai_pulse"]
        )
        self.assertEqual([row["share"] for row in body["components"]], [80.0, 20.0])
        self.assertTrue(body["has_unpublished_changes"])

        # A refused edit leaves the saved scorecard exactly as it was.
        status, body = http_put(
            self.api(f"/health/rubrics/{rubric_id}/components/"),
            {"components": [{"key": "ces", "weight": "1.0"}]},
            token=admin,
        )
        self.assertEqual(status, 400, body)
        status, body = http_get(self.api(f"/health/rubrics/{rubric_id}/"), token=admin)
        self.assertEqual(
            [row["key"] for row in body["components"]], ["licence_utilization", "ai_pulse"]
        )

        # 5. The preview, before anything is committed to the book.
        status, preview = http_post(
            self.api(f"/health/rubrics/{rubric_id}/preview/"), {}, token=admin
        )
        self.assertEqual(status, 200, preview)
        # Initech is in the segment and scorable; Hooli is in it and overridden.
        self.assertEqual(preview["scored"], 1)
        self.assertEqual(preview["overridden_excluded"], 1)
        self.assertEqual([mover["name"] for mover in preview["movers"]], ["Initech"])
        self.assertEqual(preview["movers_hidden"], 0)

        # Nothing was written: Initech still reads under the default.
        self.assertEqual(self.row(admin, initech)["health_rubric"]["name"], "Alfred default")

        # 6. Publish. Only now does a score move.
        status, published = http_post(
            self.api(f"/health/rubrics/{rubric_id}/publish/"),
            {"note": "Seats are what enterprise health means"},
            token=admin,
        )
        self.assertEqual(status, 200, published)
        self.assertEqual(published["version"]["number"], 1)
        self.assertEqual(published["version"]["published_by"], "Alice Admin")
        self.assertEqual(published["recomputed"], 1)
        self.assertEqual(published["overrides_kept"], 1)

        # 7. Inside the segment scores under the new scorecard; outside keeps
        #    the default; the hand-pinned one did not move at all.
        inside = self.row(admin, initech)
        self.assertEqual(
            inside["health_rubric"], {"id": rubric_id, "name": "Enterprise", "version": 1}
        )
        self.assertEqual(
            [row["key"] for row in inside["health_breakdown"]], ["licence_utilization", "ai_pulse"]
        )
        # Seats 20/100 at weight 8, pulse 2 of 5 at weight 2: 10 * (8*0.2 + 2*0.25) / 10.
        self.assertEqual(inside["health_score"], "2.1")

        outside = self.row(admin, globex)
        self.assertEqual(outside["health_rubric"]["name"], "Alfred default")
        self.assertEqual(len(outside["health_breakdown"]), 5)

        pinned = self.row(admin, hooli)
        self.assertEqual(pinned["health_score"], "9.0")
        # Null because a person set this, not because no scorecard exists.
        self.assertIsNone(pinned["health_rubric"])

        # 8. A night passes. The snapshots name the version that scored them.
        call_command("run_health_maintenance", "--org-email", "alice@acme.io", stdout=StringIO())
        status, body = http_get(self.api("/customers/health/"), token=admin)
        self.assertEqual(status, 200, body)
        rows = {row["id"]: row for row in body["results"]}
        self.assertEqual(rows[initech]["history"][0]["rubric_version"], 1)
        self.assertEqual(rows[globex]["history"][0]["rubric_version"], 1)

        # 9. The history reads back, with its components as frozen.
        status, body = http_get(self.api(f"/health/rubrics/{rubric_id}/versions/"), token=admin)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["count"], 1)
        entry = body["results"][0]
        self.assertEqual(entry["note"], "Seats are what enterprise health means")
        self.assertEqual(
            [(row["key"], row["weight"], row["label"]) for row in entry["components"]],
            [
                ("licence_utilization", "8.00", "Licence Utilization"),
                ("ai_pulse", "2.00", "AI Pulse"),
            ],
        )

        # Editing the working set afterwards does not rewrite what it said.
        status, body = http_put(
            self.api(f"/health/rubrics/{rubric_id}/components/"),
            {"components": [{"key": "nps", "weight": "1.0"}]},
            token=admin,
        )
        self.assertEqual(status, 200, body)
        status, body = http_get(self.api(f"/health/rubrics/{rubric_id}/versions/"), token=admin)
        self.assertEqual(
            [row["key"] for row in body["results"][0]["components"]],
            ["licence_utilization", "ai_pulse"],
        )

        # 10. Carl reads everything and writes nothing. A CSM has to be able to
        #     see why a customer scores what it does without being able to
        #     change it.
        for path in (
            "/health/catalogue/",
            "/health/rubrics/",
            f"/health/rubrics/{rubric_id}/",
            f"/health/rubrics/{rubric_id}/versions/",
        ):
            status, body = http_get(self.api(path), token=carl)
            self.assertEqual(status, 200, f"{path}: {body}")
        # On a record he owns, he sees which scorecard produced the number —
        # which is the whole point of letting a CSM read this.
        self.assertEqual(self.row(carl, carls_own)["health_rubric"]["name"], "Alfred default")
        # Alice's records stay closed to him: that is record visibility, and
        # holding the capability to *read* scorecards does not widen it.
        status, _body = http_get(self.api(f"/customers/{initech}/"), token=carl)
        self.assertEqual(status, 404)

        status, body = http_post(
            self.api("/health/rubrics/"),
            {"name": "Carl's own", "applies_to": "organization"},
            token=carl,
        )
        self.assertEqual(status, 403, body)
        status, body = http_patch(
            self.api(f"/health/rubrics/{rubric_id}/"), {"name": "Mine now"}, token=carl
        )
        self.assertEqual(status, 403, body)
        status, body = http_put(
            self.api(f"/health/rubrics/{rubric_id}/components/"),
            {"components": [{"key": "nps", "weight": "5.0"}]},
            token=carl,
        )
        self.assertEqual(status, 403, body)
        status, body = http_post(self.api(f"/health/rubrics/{rubric_id}/preview/"), {}, token=carl)
        self.assertEqual(status, 403, body)
        status, body = http_post(self.api(f"/health/rubrics/{rubric_id}/publish/"), {}, token=carl)
        self.assertEqual(status, 403, body)
        status, body = http_delete(self.api(f"/health/rubrics/{rubric_id}/"), token=carl)
        self.assertEqual(status, 403, body)

        # Nothing Carl tried changed anything.
        status, body = http_get(self.api(f"/health/rubrics/{rubric_id}/"), token=admin)
        self.assertEqual(body["name"], "Enterprise")
        self.assertEqual([row["key"] for row in body["components"]], ["nps"])

        # 11. Archiving the segment scorecard hands its records back to the
        #     default; the default itself cannot be archived at all.
        status, body = http_delete(self.api(f"/health/rubrics/{rubric_id}/"), token=admin)
        self.assertEqual(status, 204, body)
        self.assertEqual(self.row(admin, initech)["health_rubric"]["name"], "Alfred default")

        status, body = http_delete(self.api(f"/health/rubrics/{default['id']}/"), token=admin)
        self.assertEqual(status, 400, body)
        self.assertIn("detail", body)

        # 12. A tenant next door sees none of it, and its ids read as missing
        #     rather than forbidden.
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Globex Industries",
                "name": "Gus Globex",
                "email": "gus@globex.io",
                "password": "supersecret2",
            },
        )
        self.assertEqual(status, 201, body)
        stranger = body["access"]
        status, body = http_get(
            self.api("/health/rubrics/?applies_to=organization"), token=stranger
        )
        self.assertEqual([row["name"] for row in body["results"]], ["Alfred default"])
        self.assertNotEqual(body["results"][0]["id"], default["id"])
        for method, path in (
            (http_get, f"/health/rubrics/{default['id']}/"),
            (http_get, f"/health/rubrics/{rubric_id}/versions/"),
        ):
            status, body = method(self.api(path), token=stranger)
            self.assertEqual(status, 404, f"{path}: {body}")
        status, body = http_patch(
            self.api(f"/health/rubrics/{default['id']}/"), {"name": "Mine"}, token=stranger
        )
        self.assertEqual(status, 404, body)

    def test_account_scorecards_from_draft_to_published(self):
        # Delivery 2. Accounts were never scored before, so the default they
        # get is a draft and nothing moves until somebody previews and
        # publishes it. Then every Account is scored, except the one pinned.
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Alice Admin",
                "email": "alice@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)
        admin = body["access"]
        carl = self.add_user(admin, "Carl CSM", "carl@acme.io", "csmpassword1")

        # 1. The Account default exists, and is a draft.
        status, body = http_get(self.api("/health/rubrics/?applies_to=account"), token=admin)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["count"], 1)
        draft = body["results"][0]
        self.assertEqual(draft["status"], "draft")

        # 2. Three accounts under one organisation, all stored at 5.0 because
        #    that is the column default and nothing computes it yet. Hooli EMEA
        #    is pinned by hand to 9.0 through the same write field as an
        #    Organization's pin.
        initech = self.customer(admin, name="Initech")["id"]
        strong = self.created(
            f"/customers/{initech}/accounts/", {"name": "Initech EMEA", "ai_pulse_value": 5}, admin
        )["id"]
        weak = self.created(
            f"/customers/{initech}/accounts/", {"name": "Initech West", "ai_pulse_value": 1}, admin
        )["id"]
        pinned = self.created(
            f"/customers/{initech}/accounts/",
            {"name": "Initech APAC", "ai_pulse_value": 1, "health_score": "9.0"},
            admin,
        )["id"]

        def account(account_id, token=admin):
            status, body = http_get(self.api(f"/accounts/{account_id}/"), token=token)
            self.assertEqual(status, 200, body)
            return body

        self.assertEqual(account(strong)["health_score"], "5.0")
        self.assertEqual(account(strong)["health_breakdown"], [])
        self.assertIsNone(account(strong)["health_rubric"])
        self.assertEqual(account(pinned)["health_score"], "9.0")

        # 3. The nightly job leaves them alone while the scorecard is a draft.
        call_command("recalculate_health", stdout=StringIO())
        self.assertEqual(account(weak)["health_score"], "5.0")

        # 4. Pulse only, so the numbers are easy to read: 5 is a 10, 1 is a 0.
        status, body = http_put(
            self.api(f"/health/rubrics/{draft['id']}/components/"),
            {"components": [{"key": "ai_pulse", "weight": "1.0"}]},
            token=admin,
        )
        self.assertEqual(status, 200, body)

        # 5. The preview shows what publishing would do, before it does it.
        status, preview = http_post(
            self.api(f"/health/rubrics/{draft['id']}/preview/"), {}, token=admin
        )
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["moved"], {"up": 1, "down": 1, "unchanged": 0})
        self.assertEqual(preview["overridden_excluded"], 1)
        self.assertEqual(
            sorted((row["name"], row["after"]) for row in preview["movers"]),
            [("Initech EMEA", "10.0"), ("Initech West", "0.0")],
        )
        self.assertEqual(account(strong)["health_score"], "5.0")  # a preview writes nothing

        # 6. Carl can read the scorecard and cannot publish it.
        status, body = http_get(self.api(f"/health/rubrics/{draft['id']}/"), token=carl)
        self.assertEqual(status, 200, body)
        status, body = http_post(
            self.api(f"/health/rubrics/{draft['id']}/publish/"), {}, token=carl
        )
        self.assertEqual(status, 403, body)

        # 7. Alice publishes. Every account is scored but the pinned one.
        status, published = http_post(
            self.api(f"/health/rubrics/{draft['id']}/publish/"), {"note": "Go live"}, token=admin
        )
        self.assertEqual(status, 200, published)
        self.assertEqual(published["recomputed"], 2)
        self.assertEqual(published["overrides_kept"], 1)

        after = account(strong)
        self.assertEqual(after["health_score"], "10.0")
        self.assertEqual(after["health_rubric"]["name"], "Alfred default")
        self.assertEqual(after["health_rubric"]["version"], 1)
        self.assertEqual([row["key"] for row in after["health_breakdown"]], ["ai_pulse"])
        self.assertEqual(account(weak)["health_score"], "0.0")
        self.assertEqual(account(pinned)["health_score"], "9.0")
        self.assertIsNone(account(pinned)["health_rubric"])

        # 8. Clearing the pin hands Initech APAC to the scorecard.
        status, body = http_patch(
            self.api(f"/accounts/{pinned}/"), {"health_score": None}, token=admin
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(body["health_score"], "0.0")

        # 9. The Organization's own score was never part of any of this.
        self.assertEqual(self.row(admin, initech)["health_rubric"]["name"], "Alfred default")

    def test_an_archived_organisation_follows_a_publish(self):
        # Archived is off the book, so the preview leaves it out of its counts,
        # but it still resolves to the default and still opens by id. After a
        # publish its score has to be the new version's, the same version its
        # breakdown names, not last night's number under a new label.
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Alice Admin",
                "email": "alice@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)
        admin = body["access"]
        status, body = http_get(self.api("/health/rubrics/?applies_to=organization"), token=admin)
        default = body["results"][0]["id"]

        initech = self.customer(admin, name="Initech", ai_pulse_value=3)["id"]
        status, body = http_patch(
            self.api(f"/customers/{initech}/"), {"is_archived": True}, token=admin
        )
        self.assertEqual(status, 200, body)
        before = self.row(admin, initech)

        # Only the pulse counts now, so a pulse of 3 is a 5.
        status, body = http_put(
            self.api(f"/health/rubrics/{default}/components/"),
            {"components": [{"key": "ai_pulse", "weight": "1.0"}]},
            token=admin,
        )
        self.assertEqual(status, 200, body)
        status, preview = http_post(
            self.api(f"/health/rubrics/{default}/preview/"), {}, token=admin
        )
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["scored"], 0)

        status, published = http_post(
            self.api(f"/health/rubrics/{default}/publish/"), {}, token=admin
        )
        self.assertEqual(status, 200, published)
        self.assertEqual(published["recomputed"], 1)

        after = self.row(admin, initech)
        self.assertNotEqual(before["health_score"], "5.0")
        self.assertEqual(after["health_score"], "5.0")
        self.assertEqual(after["health_rubric"]["version"], 2)
        self.assertEqual([row["key"] for row in after["health_breakdown"]], ["ai_pulse"])
