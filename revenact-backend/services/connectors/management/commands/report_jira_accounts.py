"""Report the Atlassian accounts whose data Alfred keeps, and erase or refresh
what Atlassian says (services/connectors/jira_privacy.py). Runs nightly."""

from django.core.management.base import BaseCommand

from services.connectors import jira_privacy


class Command(BaseCommand):
    help = "Atlassian personal data reporting for linked Jira accounts."

    def handle(self, *args, **options):
        counts = jira_privacy.report()
        self.stdout.write(" ".join(f"{k}={v}" for k, v in counts.items()))
