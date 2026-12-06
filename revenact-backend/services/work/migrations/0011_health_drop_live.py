"""Live health, delivery 2: the health-drop source now measures a fall
against the record's own 14-day median, where 0.5 (the old default, against
one earlier month-end reading) would page for ordinary movement. A workspace
still on that default moves to the new one, 1.5; one that chose its own
number keeps it."""

from django.db import migrations

OLD, NEW = 0.5, 1.5


def raise_default(apps, schema_editor):
    WorkSettings = apps.get_model("work", "WorkSettings")
    for prefs in WorkSettings.objects.all():
        sources = prefs.sources if isinstance(prefs.sources, dict) else {}
        source = sources.get("health_drop")
        if isinstance(source, dict) and source.get("drop") == OLD:
            source["drop"] = NEW
            prefs.sources = sources
            prefs.save(update_fields=["sources"])


class Migration(migrations.Migration):
    dependencies = [("work", "0010_slack_handover")]

    operations = [migrations.RunPython(raise_default, migrations.RunPython.noop)]
