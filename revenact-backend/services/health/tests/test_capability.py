"""`manage_health_rubric`: who holds it, and who is given it on deploy.

The permission class and the capability key live in `services/accounts`
alongside their five siblings rather than in this app, because that is where
the vocabulary is defined and where every view already looks for it. The tests
live here because this feature is the only thing that uses it.

The 403-on-write half of HRA-2 belongs to Task 8, where the views exist. What
can be proved now is that the right roles hold the key and the wrong ones do
not, including on tenants created before the migration that tops them up.
"""

from importlib import import_module

from django.apps import apps as live_apps
from django.test import RequestFactory, TestCase

from services.accounts.capabilities import ALL_CAPABILITIES, Capability
from services.accounts.models import Organisation, Role, User
from services.accounts.permissions import CanManageHealthRubric

migration = import_module("services.accounts.migrations.0018_admin_gains_manage_health_rubric")


class VocabularyTests(TestCase):
    def test_the_key_is_part_of_the_closed_set(self):
        self.assertIn(Capability.MANAGE_HEALTH_RUBRIC, Capability)
        self.assertIn("manage_health_rubric", ALL_CAPABILITIES)

    def test_it_is_not_a_rename_of_an_existing_key(self):
        self.assertEqual(len(ALL_CAPABILITIES), len(set(ALL_CAPABILITIES)))
        self.assertIn("manage_org_settings", ALL_CAPABILITIES)


class SystemRoleTests(TestCase):
    """A new tenant's Admin holds everything, and its CSM holds nothing."""

    def setUp(self):
        self.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        self.roles = self.org.ensure_system_roles()

    def test_a_new_tenants_admin_holds_it(self):
        self.assertIn("manage_health_rubric", self.roles["admin"].permissions)

    def test_a_new_tenants_csm_does_not(self):
        self.assertNotIn("manage_health_rubric", self.roles["csm"].permissions)

    def test_ensure_system_roles_stays_idempotent(self):
        again = self.org.ensure_system_roles()
        self.assertEqual(again["admin"].pk, self.roles["admin"].pk)
        self.assertEqual(Role.objects.filter(organisation=self.org).count(), 2)


class PermissionClassTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        self.admin = User.objects.create_user(
            email="alice@acme.io",
            password="supersecret1",
            name="Alice Admin",
            organisation=self.org,
            role=User.Role.ADMIN,
        )
        self.csm = User.objects.create_user(
            email="carl@acme.io",
            password="supersecret1",
            name="Carl CSM",
            organisation=self.org,
            role=User.Role.CSM,
        )
        self.request = RequestFactory().get("/api/v1/health/rubrics/")

    def allows(self, user):
        self.request.user = user
        return CanManageHealthRubric().has_permission(self.request, None)

    def test_an_admin_is_allowed(self):
        self.assertTrue(self.allows(self.admin))

    def test_a_csm_is_not(self):
        self.assertFalse(self.allows(self.csm))

    def test_an_anonymous_caller_is_not(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertFalse(self.allows(AnonymousUser()))


class MigrationTests(TestCase):
    """The top-up for tenants that existed before this shipped.

    The migration's functions are called directly with the live app registry:
    `apps.get_model` behaves the same either way, and this tests the function
    that will actually run rather than a reimplementation of it.
    """

    def setUp(self):
        self.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        self.org.ensure_system_roles()
        self.admin_role = Role.objects.get(organisation=self.org, slug="admin")
        # An organisation from before the capability existed.
        self.admin_role.permissions = [
            key for key in self.admin_role.permissions if key != "manage_health_rubric"
        ]
        self.admin_role.save(update_fields=["permissions"])
        self.custom = Role.objects.create(
            organisation=self.org,
            name="Support lead",
            slug="support-lead",
            permissions=["manage_users"],
            is_system=False,
        )

    def run_forwards(self):
        migration.grant_to_system_admins(live_apps, None)

    def test_an_existing_admin_is_topped_up(self):
        self.run_forwards()
        self.admin_role.refresh_from_db()
        self.assertIn("manage_health_rubric", self.admin_role.permissions)

    def test_its_other_capabilities_are_left_alone(self):
        before = set(self.admin_role.permissions)
        self.run_forwards()
        self.admin_role.refresh_from_db()
        self.assertTrue(before.issubset(set(self.admin_role.permissions)))

    def test_a_role_the_tenant_invented_is_not_widened(self):
        self.run_forwards()
        self.custom.refresh_from_db()
        self.assertEqual(self.custom.permissions, ["manage_users"])

    def test_running_it_twice_adds_one_key(self):
        self.run_forwards()
        self.run_forwards()
        self.admin_role.refresh_from_db()
        self.assertEqual(self.admin_role.permissions.count("manage_health_rubric"), 1)

    def test_it_reverses(self):
        self.run_forwards()
        migration.revoke_from_system_admins(live_apps, None)
        self.admin_role.refresh_from_db()
        self.assertNotIn("manage_health_rubric", self.admin_role.permissions)
        self.assertIn("manage_users", self.admin_role.permissions)


class MessageTests(TestCase):
    """The string a 403 body carries. Checked because every class in
    permissions.py is a near-copy of its neighbour, which is exactly how one
    ends up refusing a health edit by talking about exchange rates."""

    def test_it_talks_about_health_scoring(self):
        message = CanManageHealthRubric.message
        self.assertIn("health scoring", message)
        self.assertNotIn("exchange rates", message)

    def test_every_capability_class_has_its_own_message(self):
        from services.accounts import permissions

        classes = [
            value
            for value in vars(permissions).values()
            if isinstance(value, type)
            and issubclass(value, permissions.HasCapability)
            and value is not permissions.HasCapability
            and value.message != permissions.HasCapability.message
        ]
        messages = [cls.message for cls in classes]
        self.assertEqual(len(messages), len(set(messages)), sorted(messages))
