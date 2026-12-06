"""Atlassian's personal data reporting for the Jira OAuth app (3LO).

An app shared with other Atlassian accounts must say which accounts' personal
data it keeps, at least every 15 days, and act on the answer:

- `closed`: the account was closed. Its data is erased: the person's link
  (the name, the email and the tokens) is deleted, and the deletion audited.
- `updated`: the person changed their profile. The name and email are read
  again with the person's own token; when that isn't possible they are
  blanked rather than kept stale.

What this app keeps about an Atlassian account is a `JiraLink`: the account
id, its display name and email. The nightly job runs `report()` daily.
https://developer.atlassian.com/cloud/jira/platform/user-privacy-developer-guide/
"""

import logging
from datetime import UTC

from django.db import transaction
from django.utils import timezone

from core import audit

from . import jira_links
from .models import JiraLink
from .providers.base import ProviderError, http_json

logger = logging.getLogger(__name__)

REPORT_URL = f"{jira_links.API}/app/report-accounts/"
#: Atlassian takes at most 90 accounts per request.
BATCH = 90
CLOSED = "closed"
UPDATED = "updated"


def _iso(moment):
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _reporting_token():
    """An access token from any working link: the report is the app's, any
    person who granted it can carry it. None when no link works."""
    for link in JiraLink.objects.filter(status=JiraLink.Status.LINKED).order_by("pk"):
        try:
            return jira_links.fresh_token(link)
        except (jira_links.LinkLost, jira_links.LinkUnreachable):
            continue
    return None


def _accounts():
    """{account_id: when its data was last read}, the oldest read per account."""
    seen = {}
    for account_id, linked_at, profile_at in JiraLink.objects.values_list(
        "account_id", "linked_at", "profile_at"
    ):
        read = profile_at or linked_at
        if account_id not in seen or read < seen[account_id]:
            seen[account_id] = read
    return seen


def _erase(account_id):
    links = list(JiraLink.objects.filter(account_id=account_id).select_related("organisation"))
    with transaction.atomic():
        for link in links:
            audit.record(  # SOC2:LOG-01 a closed Atlassian account's data is erased
                "jira.unlink",
                organisation=link.organisation,
                target=link,
                target_repr=f"Jira link {link.pk}",
                metadata={"reason": "atlassian_account_closed"},
            )
            link.delete()
    return len(links)


def _profile(link):
    """(name, email) read again with the link's own token, or None."""
    try:
        token = jira_links.fresh_token(link)
        sites = jira_links.resources(token) or link.sites
        if not sites:
            return None
        me = jira_links.myself(token, sites[0]["cloud_id"])
    except (jira_links.LinkLost, jira_links.LinkUnreachable, ProviderError, KeyError):
        return None
    if not isinstance(me, dict) or me.get("accountId") != link.account_id:
        return None
    return str(me.get("displayName") or "")[:150], str(me.get("emailAddress") or "")[:254]


def _refresh(account_id, now):
    refreshed = blanked = 0
    for link in JiraLink.objects.filter(account_id=account_id):
        profile = _profile(link)
        if profile is None:
            # Stale personal data is not kept: blanked until the person links again.
            link.name, link.email = "", ""
            blanked += 1
        else:
            link.name, link.email = profile
            refreshed += 1
        link.profile_at = now
        link.save(update_fields=["name", "email", "profile_at"])
    return refreshed, blanked


def report(*, now=None):
    """Report every stored account to Atlassian and act on its answer.
    Returns counts; never raises for Atlassian's errors (the next run retries)."""
    now = now or timezone.now()
    counts = {"reported": 0, "erased": 0, "refreshed": 0, "blanked": 0, "failed": 0}
    if not jira_links.configured():
        return counts
    accounts = _accounts()
    if not accounts:
        return counts
    token = _reporting_token()
    if token is None:
        logger.warning("jira privacy report skipped: no working Jira link to report with")
        counts["failed"] = len(accounts)
        return counts
    ids = sorted(accounts)
    for start in range(0, len(ids), BATCH):
        batch = ids[start : start + BATCH]
        try:
            answer = http_json(
                "POST",
                REPORT_URL,
                headers={"Authorization": f"Bearer {token}"},
                data={
                    "accounts": [{"accountId": a, "updatedAt": _iso(accounts[a])} for a in batch]
                },
            )
        except ProviderError as exc:
            logger.warning("jira privacy report failed: %s", exc.status or "no answer")
            counts["failed"] += len(ids) - start
            break
        counts["reported"] += len(batch)
        for row in (answer or {}).get("accounts") or []:
            account_id, state = row.get("accountId"), row.get("status")
            if account_id not in batch:
                continue
            if state == CLOSED:
                counts["erased"] += _erase(account_id)
            elif state == UPDATED:
                refreshed, blanked = _refresh(account_id, now)
                counts["refreshed"] += refreshed
                counts["blanked"] += blanked
    return counts
