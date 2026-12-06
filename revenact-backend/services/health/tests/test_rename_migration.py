"""0005: the seeded "Revenact default" scorecards follow the product rename;
any other name is left alone."""

import importlib

from django.apps import apps as global_apps
from django.test import TestCase

from services.accounts.models import Organisation
from services.health.models import Rubric

migration = importlib.import_module(
    "services.health.migrations.0005_rename_default_rubrics_to_alfred"
)


class RenameDefaultRubricsTests(TestCase):
    def test_renames_only_the_seeded_default_and_reverses(self):
        org = Organisation.objects.create(name="Initech")
        Rubric.objects.filter(organisation=org).delete()
        seeded = Rubric.objects.create(organisation=org, name="Revenact default")
        other_org = Organisation.objects.create(name="Globex")
        Rubric.objects.filter(organisation=other_org).delete()
        custom = Rubric.objects.create(organisation=other_org, name="Enterprise")

        migration.rename(global_apps, None)
        seeded.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual((seeded.name, custom.name), ("Alfred default", "Enterprise"))

        migration.restore(global_apps, None)
        seeded.refresh_from_db()
        self.assertEqual(seeded.name, "Revenact default")
