from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from services.accounts.models import Organisation, User
from services.customers.models import Customer
from services.identity.models import OrganizationDomain
from services.knowledge.models import Contribution, FunctionOwner

PASSWORD = "judges-only-pass-1"
WORKSPACE = "tryalfred.onmicrosoft.com"
#: The three real seats' addresses on the Microsoft 365 tenant.
SEAT = {
    "tushar": f"tusharaggarwal@{WORKSPACE}",
    "jesh": f"jeshsanghvi@{WORKSPACE}",
    "faiz": f"mohdfaiz@{WORKSPACE}",
}


def seed_alfee(password=PASSWORD):
    out, err = StringIO(), StringIO()
    with patch.dict("os.environ", {"ALFEE_DEMO_PASSWORD": password}):
        call_command("seed_alfee", stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


class SeedAlfeeTests(TestCase):
    def test_refuses_without_a_long_enough_password(self):
        for password in ("", "short"):
            with self.subTest(password=password), self.assertRaises(CommandError):
                seed_alfee(password)
        self.assertFalse(Organisation.objects.filter(name="Alfred").exists())

    def test_seeds_the_whole_book_with_the_fixed_alfred_cast(self):
        """One person per seat, always: Tushar admin, Jesh the CSM who owns
        every customer, Faiz sales, Priya engineering, Mei analytics, each the
        account team's owner of their function on every customer."""
        _, err = seed_alfee()
        self.assertNotIn("failed", err, err)

        org = Organisation.objects.get(name="Alfred")
        people = {u.email: u for u in User.objects.filter(organisation=org, is_active=True)}
        self.assertEqual(
            set(people),
            set(SEAT.values()) | {f"{p}@alfee.io" for p in ("priya", "mei")},
        )
        tushar, faiz, jesh = (people[SEAT[p]] for p in ("tushar", "faiz", "jesh"))
        priya, mei = people["priya@alfee.io"], people["mei@alfee.io"]
        self.assertEqual(
            [(u.role.name, u.function) for u in (tushar, jesh, faiz, priya, mei)],
            [
                ("Admin", User.Function.LEADERSHIP),
                ("CSM", User.Function.CS),
                ("Sales", User.Function.SALES),
                ("Engineering", User.Function.ENGINEERING),
                ("Analytics", User.Function.ANALYTICS),
            ],
        )
        self.assertEqual({u.reports_to for u in (jesh, faiz, priya, mei)}, {tushar})
        self.assertIsNone(tushar.reports_to)
        for user in people.values():
            self.assertTrue(user.check_password(PASSWORD), user.email)

        customers = Customer.objects.filter(organisation=org)
        self.assertGreater(customers.count(), 5)
        self.assertEqual(set(customers.values_list("owner", flat=True)), {jesh.pk})
        for function, person in (("sales", faiz), ("engineering", priya), ("analytics", mei)):
            owners = FunctionOwner.objects.filter(customer__organisation=org, function=function)
            self.assertEqual(owners.count(), customers.count(), function)
            self.assertEqual(set(owners.values_list("user", flat=True)), {person.pk}, function)
        self.assertGreater(Contribution.objects.filter(organisation=org).count(), 5)
        self.assertFalse(User.objects.filter(email__endswith="@acme.io").exists())

    def test_an_alfred_seeded_with_the_old_cast_moves_to_the_fixed_one(self):
        """Production's Alfred had Faiz and Jesh as CSMs splitting the book and
        Raj in sales: a re-seed hands the book to Jesh, makes Faiz sales and
        retires Raj, keeping everyone's logins."""
        seed_alfee()
        org = Organisation.objects.get(name="Alfred")
        faiz = User.objects.get(email=SEAT["faiz"])
        raj = User.objects.create_user(
            email="raj@alfee.io",
            password=PASSWORD,
            name="Raj Mehta",
            organisation=org,
            function=User.Function.SALES,
        )
        Customer.objects.filter(organisation=org).update(owner=faiz)
        User.objects.filter(pk=faiz.pk).update(function=User.Function.CS)
        seed_alfee()
        faiz.refresh_from_db()
        raj.refresh_from_db()
        jesh = User.objects.get(email=SEAT["jesh"])
        self.assertEqual((faiz.function, faiz.role.name, faiz.is_active), ("sales", "Sales", True))
        self.assertFalse(raj.is_active)
        self.assertFalse(FunctionOwner.objects.filter(user=raj).exists())
        self.assertEqual(
            set(Customer.objects.filter(organisation=org).values_list("owner", flat=True)),
            {jesh.pk},
        )

    def test_runs_again_without_duplicating(self):
        seed_alfee()
        before = (Customer.objects.count(), Contribution.objects.count(), User.objects.count())
        seed_alfee()
        after = (Customer.objects.count(), Contribution.objects.count(), User.objects.count())
        self.assertEqual(before, after)

    def test_the_workspace_domain_waits_for_staff_verification(self):
        seed_alfee()
        seed_alfee()
        domain = OrganizationDomain.objects.get(domain=WORKSPACE)
        self.assertEqual(domain.organisation.name, "Alfred")
        self.assertEqual(domain.verification_status, OrganizationDomain.VerificationStatus.PENDING)
        self.assertTrue(domain.verification_token)

    def test_moves_an_existing_alfee_workspace_in_place(self):
        """Production already holds Alfee: rename it, never seed a second book."""
        org = Organisation.objects.create(name="Alfee")
        old = User.objects.create_user(
            email="tushar@alfee.io", password=PASSWORD, name="Tushar", organisation=org
        )
        out, err = seed_alfee()
        self.assertNotIn("failed", err, err)

        org.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual(org.name, "Alfred")
        self.assertEqual(old.email, SEAT["tushar"])
        self.assertFalse(Organisation.objects.filter(name="Alfee").exists())
        self.assertEqual(Organisation.objects.filter(name="Alfred").count(), 1)
        self.assertIn("renamed Alfee to Alfred", out)
        self.assertIn(f"tushar@alfee.io is now {SEAT['tushar']}", out)

    def test_acme_and_alfee_live_side_by_side(self):
        call_command("seed_demo", stdout=StringIO(), stderr=StringIO())
        seed_alfee()
        acme, alfee = (
            Organisation.objects.get(name="Acme Inc"),
            Organisation.objects.get(name="Alfred"),
        )
        self.assertEqual(User.objects.get(email="dana@acme.io").reports_to.email, "carl@acme.io")
        self.assertTrue(User.objects.get(email="alice@acme.io").check_password("supersecret1"))
        self.assertFalse(
            User.objects.filter(organisation=acme, email__endswith="@alfee.io").exists()
        )
        self.assertFalse(
            User.objects.filter(organisation=alfee, email__endswith="@acme.io").exists()
        )
        self.assertEqual(
            Customer.objects.filter(organisation=acme).count(),
            Customer.objects.filter(organisation=alfee).count(),
        )


class MoveToMicrosoftTests(TestCase):
    """The three real seats leave the expired Google Workspace in place: same
    people, same books, new addresses; a second run changes nothing."""

    def test_renames_the_google_workspace_seats_in_place(self):
        seed_alfee()
        org = Organisation.objects.get(name="Alfred")
        old = {
            "tushar": "tushar@tryalfred.onworkspace.com",
            "jesh": "jesh@tryalfred.onworkspace.com",
        }
        for key, address in old.items():
            User.objects.filter(email=SEAT[key]).update(email=address)
        ids = {key: User.objects.get(email=address).pk for key, address in old.items()}
        owned = Customer.objects.filter(organisation=org, owner_id=ids["jesh"]).count()

        out, err = seed_alfee()

        self.assertNotIn("failed", err, err)
        for key in old:
            self.assertEqual(User.objects.get(pk=ids[key]).email, SEAT[key])
        self.assertIn(f"jesh@tryalfred.onworkspace.com is now {SEAT['jesh']}", out)
        self.assertFalse(User.objects.filter(email__endswith="@tryalfred.onworkspace.com").exists())
        self.assertEqual(
            Customer.objects.filter(organisation=org, owner_id=ids["jesh"]).count(), owned
        )
        self.assertEqual(User.objects.filter(organisation=org, is_active=True).count(), 5)
