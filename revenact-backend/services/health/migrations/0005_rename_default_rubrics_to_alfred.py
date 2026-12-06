"""Existing tenants' seeded scorecards were named "Revenact default" (0002,
0004); new tenants get "Alfred default" (provisioning.py). The name is shown
in Settings, so the old ones follow the product rename. Nothing looks a
rubric up by this name."""

from django.db import migrations

OLD = "Revenact default"
NEW = "Alfred default"


def rename(apps, schema_editor, old=OLD, new=NEW):
    # Names are not unique, so a plain update cannot collide.
    apps.get_model("health", "Rubric").objects.filter(name=old).update(name=new)


def restore(apps, schema_editor):
    rename(apps, schema_editor, old=NEW, new=OLD)


class Migration(migrations.Migration):
    dependencies = [("health", "0004_seed_account_default_drafts")]

    operations = [migrations.RunPython(rename, restore)]
