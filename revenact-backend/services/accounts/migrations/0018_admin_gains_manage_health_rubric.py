from django.db import migrations

# Named here rather than imported from services/accounts/capabilities.py for
# the reason 0005 gives: a data migration has to keep meaning what it meant the
# day it ran, so it must not read a live module whose contents change later.
CAPABILITY = "manage_health_rubric"


def grant_to_system_admins(apps, schema_editor):
    """Give every existing organisation's built-in Admin role the new key.

    `ensure_system_roles` builds a *new* organisation's Admin from
    `ALL_CAPABILITIES`, so new tenants get this for free; the roles that
    already exist carry a stored list that has to be topped up here, or every
    admin in the product would find the feature closed to them.

    Only `is_system` Admin rows. A role an org invented for itself is their
    decision about who may do what, and a deploy must not quietly widen it.
    """
    Role = apps.get_model("accounts", "Role")
    for role in Role.objects.filter(is_system=True, slug="admin"):
        if CAPABILITY not in role.permissions:
            role.permissions = [*role.permissions, CAPABILITY]
            role.save(update_fields=["permissions"])


def revoke_from_system_admins(apps, schema_editor):
    """Reverse: take it back off the same rows, leaving everything else alone."""
    Role = apps.get_model("accounts", "Role")
    for role in Role.objects.filter(is_system=True, slug="admin"):
        if CAPABILITY in role.permissions:
            role.permissions = [key for key in role.permissions if key != CAPABILITY]
            role.save(update_fields=["permissions"])


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0017_organisation_fast_lane"),
    ]

    operations = [
        migrations.RunPython(grant_to_system_admins, revoke_from_system_admins),
    ]
