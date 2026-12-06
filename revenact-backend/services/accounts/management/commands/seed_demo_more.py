"""The rest of the platform for the demo video (owner, 2026-10-19): Alfred's
Segments, Scenarios, Surveys and Campaigns pages were empty, so the builders
had nothing to start from or show. This seeds a finished state on Alfred's
own customers, owned by Jesh (the CSM) and shared with the workspace:

- Segments: "Renewals in the next 90 days" and "Health average or poor"
  (rules, counted now), and "Champions at at-risk customers" (contacts).
- A scenario, "At-risk renewal save play": Start, then a Condition on the
  health score, then on Yes a task for the owner and a notice, on No a
  check-in task, then End; with three past runs and their logs. Each
  branch names the Condition node's own output handle ("yes"/"no"), or
  React Flow picks one and the canvas draws the labels crossed. That
  node's handles are No on the left and Yes on the right, so the Yes
  branch is laid out on the right and the No branch on the left: mirror
  them and the handles are right but the two edges cross on screen. Left
  active, which only changes the chip: the entry is Run Now, and
  signals.py fires On Event triggers alone, so nothing runs by itself.
- A survey send, "Q4 CSAT", sent a week ago to the champions segment, most
  invites answered with scores and comments.
- Campaigns: "Q4 renewal check-in" (a draft on the renewals contacts) and
  "October product update" (sent a week ago, every delivery sent).

"Seed the state, not the side effect": nothing is emailed, no scenario
runs, no task is made. Alfred only (seed_alfee first). Idempotent: rows are
matched by name and updated. A dry run by default; `--apply` writes.

    python manage.py seed_demo_more            # counts only
    python manage.py seed_demo_more --apply    # writes
"""

from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from services.accounts.models import User
from services.campaigns.models import Campaign, CampaignDelivery, CampaignSend, empty_counts
from services.customers.models import Contact, Customer
from services.scenarios.models import Scenario, ScenarioRun
from services.segments.evaluate import member_ids
from services.segments.models import Segment
from services.surveys.models import LINK_DAYS, SurveyInvite, SurveySend
from services.surveys.tokens import new_token

from .seed_alfee import JESH, ORG_NAME

RENEWALS = "Renewals in the next 90 days"
AT_RISK = "Health average or poor"
CHAMPIONS = "Champions at at-risk customers"
SCENARIO = "At-risk renewal save play"
SURVEY = "Q4 CSAT"
DRAFT = "Q4 renewal check-in"
SENT = "October product update"
#: CSAT scores (1 to 5) and comments, in turn, for the answered invites.
ANSWERS = [
    (5, "Support has been quick to respond this quarter."),
    (4, ""),
    (2, "The EU delivery delays hurt our sign-ups."),
    (5, "Great onboarding for the new team."),
    (3, "Fine overall; reporting could be clearer."),
    (4, "Jesh has been very helpful."),
    (1, "Still waiting on a fix for the outage."),
    (4, ""),
]
#: Of every this many invites, one is left unanswered.
UNANSWERED_EVERY = 4


def _nodes():
    """The canvas as the builder saves it (React Flow nodes and edges)."""
    nodes = [
        {
            "id": "entry",
            "type": "entry",
            "position": {"x": 250, "y": 0},
            "data": {"action": "Run Now", "label": "Start"},
        },
        {
            "id": "check",
            "type": "operator",
            "position": {"x": 250, "y": 140},
            "data": {
                "action": "Condition",
                "label": "Health below 6?",
                "conditionKind": "attribute",
                "conditionAttribute": "health_score",
                "conditionOperator": "less_than",
                "conditionValue": "6",
            },
        },
        {
            "id": "save",
            "type": "action",
            "position": {"x": 440, "y": 300},
            "data": {
                "action": "Create Task",
                "label": "Book a save call",
                "taskTitle": "Book a save call before the renewal",
            },
        },
        {
            "id": "tell",
            "type": "action",
            "position": {"x": 440, "y": 440},
            "data": {
                "action": "Notify",
                "label": "Tell the owner",
                "notifyWho": "owner",
                "notifyMessage": "A renewal at risk needs a save call.",
            },
        },
        {
            "id": "checkin",
            "type": "action",
            "position": {"x": 60, "y": 300},
            "data": {
                "action": "Create Task",
                "label": "Renewal check-in",
                "taskTitle": "Renewal check-in with the champion",
            },
        },
        {
            "id": "end",
            "type": "action",
            "position": {"x": 250, "y": 580},
            "data": {"action": "End", "label": "End"},
        },
    ]
    edges = [
        {"id": "e1", "source": "entry", "target": "check", "type": "interactive"},
        {
            "id": "e2",
            "source": "check",
            "sourceHandle": "yes",
            "target": "save",
            "label": "Yes",
            "type": "interactive",
        },
        {
            "id": "e3",
            "source": "check",
            "sourceHandle": "no",
            "target": "checkin",
            "label": "No",
            "type": "interactive",
        },
        {"id": "e4", "source": "save", "target": "tell", "type": "interactive"},
        {"id": "e5", "source": "tell", "target": "end", "type": "interactive"},
        {"id": "e6", "source": "checkin", "target": "end", "type": "interactive"},
    ]
    return nodes, edges


def _log(customer):
    """A past run's log, as the engine writes it, from the customer's health."""
    low = customer.health_score is not None and customer.health_score < 6
    score = customer.health_score
    log = [
        {
            "node_id": "check",
            "action": "Condition",
            "status": "ok",
            "detail": f"Condition evaluated to {low}. health_score = {score}.",
        }
    ]
    if low:
        log += [
            {
                "node_id": "save",
                "action": "Create Task",
                "status": "ok",
                "detail": "Task created: Book a save call before the renewal.",
            },
            {
                "node_id": "tell",
                "action": "Notify",
                "status": "ok",
                "detail": "Notified the owner.",
            },
        ]
    else:
        log.append(
            {
                "node_id": "checkin",
                "action": "Create Task",
                "status": "ok",
                "detail": "Task created: Renewal check-in with the champion.",
            }
        )
    log.append({"node_id": "end", "action": "End", "status": "ok", "detail": "End of flow."})
    return log


class Command(BaseCommand):
    help = "Seeds Alfred's segments, a scenario, a survey send and campaigns (dry run by default)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write the rows.")

    def handle(self, *args, **options):
        owner = (
            User.objects.filter(email__iexact=JESH, is_active=True)
            .select_related("organisation")
            .first()
        )
        if owner is None or owner.organisation is None:
            raise CommandError(f"There is no active {JESH}: run seed_alfee first.")
        organisation = owner.organisation
        if organisation.name != ORG_NAME:
            raise CommandError(f"{JESH} is in {organisation.name!r}, not {ORG_NAME}: refusing.")
        if not Customer.objects.filter(organisation=organisation).exists():
            raise CommandError(f"{ORG_NAME} has no customers: run seed_alfee first.")
        apply = options["apply"]
        with transaction.atomic():
            counts = self._seed(organisation, owner)
            if not apply:
                transaction.set_rollback(True)
        verb = "wrote" if apply else "would write"
        line = ", ".join(f"{name} {n}" for name, n in counts.items())
        self.stdout.write(f"seed_demo_more: {verb} on {ORG_NAME} (org {organisation.pk}): {line}")
        self.stderr.write(f"seed_demo_more: {verb} {line}")
        if not apply:
            self.stdout.write("Dry run: nothing was written. Pass --apply to write.")

    def _segment(self, organisation, owner, name, kind, *, rules=None, pinned=(), description=""):
        segment, _ = Segment.objects.update_or_create(
            organisation=organisation,
            owner=owner,
            name=name,
            defaults={
                "kind": kind,
                "description": description,
                "rules": rules or {"match": "all", "conditions": []},
                "pinned_ids": list(pinned),
                "sharing": Segment.Sharing.WORKSPACE,
            },
        )
        found = member_ids(segment, owner, today=timezone.localdate())
        Segment.objects.filter(pk=segment.pk).update(member_count=len(found))
        return segment, list(found)

    def _seed(self, organisation, owner):
        now = timezone.now()
        renewals, renewing = self._segment(
            organisation,
            owner,
            RENEWALS,
            "customer",
            rules={
                "match": "all",
                "conditions": [{"field": "renewal_date", "op": "within_next", "value": 90}],
            },
            description="Every customer renewing in the next 90 days.",
        )
        at_risk, risky = self._segment(
            organisation,
            owner,
            AT_RISK,
            "customer",
            rules={
                "match": "all",
                "conditions": [
                    {"field": "health_category", "op": "in", "value": ["average", "poor"]}
                ],
            },
            description="Customers whose health is average or poor.",
        )
        champions = list(
            Contact.objects.filter(customer_id__in=risky or renewing, role="champion")
            .exclude(email="")
            .order_by("customer__name", "name")[:24]
        )
        people, _ = self._segment(
            organisation,
            owner,
            CHAMPIONS,
            "contact",
            pinned=[c.pk for c in champions],
            description="The champion at each at-risk customer: the survey's audience.",
        )

        nodes, edges = _nodes()
        scenario, _ = Scenario.objects.update_or_create(
            organisation=organisation,
            name=SCENARIO,
            defaults={
                "nodes": nodes,
                "edges": edges,
                "apply_to": Scenario.ApplyTo.ORGANIZATIONS,
                "is_active": True,
            },
        )
        runs = 0
        if not scenario.runs.exists():
            for days, customer in enumerate(
                Customer.objects.filter(pk__in=risky or renewing).order_by("health_score", "name")[
                    :3
                ],
                start=1,
            ):
                run = ScenarioRun.objects.create(
                    scenario=scenario,
                    customer=customer,
                    triggered_by=ScenarioRun.TriggeredBy.MANUAL,
                    log=_log(customer),
                    finished_at=now - timedelta(days=days),
                )
                ScenarioRun.objects.filter(pk=run.pk).update(started_at=now - timedelta(days=days))
                runs += 1

        sent_at = now - timedelta(days=7)
        survey, _ = SurveySend.objects.update_or_create(
            organisation=organisation,
            owner=owner,
            name=SURVEY,
            defaults={
                "survey_type": "csat",
                "subject": "How are we doing, {first_name}?",
                "intro": "Two minutes to tell us how this quarter went.",
                "segment": people,
                "roles": ["champion"],
                "status": SurveySend.Status.SENT,
                "sharing": SurveySend.Sharing.WORKSPACE,
                "started_at": sent_at,
                "sent_at": sent_at,
                "counts": {
                    "audience": len(champions),
                    "sent": len(champions),
                    "failed": 0,
                    "skipped_recent": 0,
                    "skipped_no_email": 0,
                    "skipped_cap": 0,
                },
            },
        )
        invites = 0
        if not survey.invites.exists():
            for n, person in enumerate(champions):
                answered = (n + 1) % UNANSWERED_EVERY != 0
                score, comment = ANSWERS[n % len(ANSWERS)]
                SurveyInvite.objects.create(
                    send=survey,
                    contact=person,
                    customer_id=person.customer_id,
                    account_id=person.account_id,
                    email=person.email,
                    token_hash=new_token()[1],
                    expires_at=sent_at + timedelta(days=LINK_DAYS),
                    status=SurveyInvite.Status.ANSWERED
                    if answered
                    else SurveyInvite.Status.PENDING,
                    score=score if answered else None,
                    comment=comment if answered else "",
                    answered_at=sent_at + timedelta(hours=6 + n) if answered else None,
                )
                invites += 1

        renewal_people = list(
            Contact.objects.filter(customer_id__in=renewing).exclude(email="").order_by("name")[:40]
        )
        audience, _ = self._segment(
            organisation,
            owner,
            "Contacts at renewing customers",
            "contact",
            pinned=[c.pk for c in renewal_people],
            description="Everyone we talk to at a customer renewing in 90 days.",
        )
        common = {
            "owner": owner,
            "segment": audience,
            "roles": [],
            "sharing": Campaign.Sharing.WORKSPACE,
        }
        Campaign.objects.update_or_create(
            organisation=organisation,
            name=DRAFT,
            defaults={
                **common,
                "subject": "Planning {organisation}'s renewal, {first_name}",
                "body": (
                    "Hi {first_name},\n\nAs {organisation}'s renewal comes up, I'd love 20 "
                    "minutes to look back at the year and plan the next one.\n\n{sender_name}"
                ),
                "status": Campaign.Status.DRAFT,
            },
        )
        sent, _ = Campaign.objects.update_or_create(
            organisation=organisation,
            name=SENT,
            defaults={
                **common,
                "subject": "What's new in October",
                "body": (
                    "Hi {first_name},\n\nA quick look at what shipped this month.\n\n{sender_name}"
                ),
                "status": Campaign.Status.ACTIVE,
            },
        )
        deliveries = 0
        if not sent.sends.exists() and renewal_people:
            send = CampaignSend.objects.create(
                campaign=sent,
                kind=CampaignSend.Kind.MANUAL,
                status=CampaignSend.Status.SENT,
                sent_by=owner,
                started_at=sent_at,
                finished_at=sent_at,
                subject=sent.subject,
                body=sent.body,
                counts={
                    **empty_counts(),
                    "reached": len(renewal_people),
                    "sent": len(renewal_people),
                },
            )
            CampaignDelivery.objects.bulk_create(
                [
                    CampaignDelivery(
                        send=send, contact=c, status=CampaignDelivery.Status.SENT, sent_at=sent_at
                    )
                    for c in renewal_people
                ]
            )
            deliveries = len(renewal_people)
        return {
            "segments": 4,
            "renewing": len(renewing),
            "at_risk": len(risky),
            "champions": len(champions),
            "scenario_runs": runs,
            "survey_invites": invites,
            "campaigns": 2,
            "deliveries": deliveries,
        }
