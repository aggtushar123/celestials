"""Yes or No on one item, from a tap or a word (AM-7).

Not a second way to decide: each answer calls the function the web's own
route calls (`work.deciding`, `agents.bundle_run`), so the rights checks,
the locking and what is written are the same, and the same audit events are
recorded, marked `via: mobile`.

**The guard.** Running a bundle that has a step reaching outside Alfred (an
email to a customer, a Slack reply, a Jira issue) needs `confirmed`. Without
it the answer is `needs_confirmation` and a list of what would leave, and
nothing has run. One tap, or one misheard word, can never send anything."""

from dataclasses import dataclass, field

from rest_framework.exceptions import NotFound, PermissionDenied

from core import audit
from services.agents import bundle_run
from services.agents.bundle_payloads import bundle_for
from services.agents.models import AgentBundle
from services.metrics.models import AgentAction
from services.work import deciding as work_deciding
from services.work.clock import today_for
from services.work.models import Recommendation
from services.work.rec_access import decided_as, openable

from . import feed

YES, NO = "yes", "no"
DONE, NEEDS_CONFIRMATION, ALREADY_DECIDED = "done", "needs_confirmation", "already_decided"
NOT_FOUND = "That item is no longer waiting."
CANT_DECIDE = "You can't decide this one."


@dataclass
class Outcome:
    status: str
    #: What a confirmation would send outside (`needs_confirmation`).
    confirm: list = field(default_factory=list)
    #: What was done, for the app to say back ("Assigned to Carl CSM").
    summary: str = ""
    #: A refusal from the function the web calls, passed through as it is.
    refusal: tuple | None = None


def _suggestion(reader, pk, answer, request):
    rows = Recommendation.objects.filter(organisation_id=reader.organisation_id, pk=pk)
    # SOC2:AUTH-02 a suggestion about a record the caller can't open reads as missing
    rec = openable(reader, rows).first()
    if rec is None:
        raise NotFound(NOT_FOUND)
    if decided_as(reader, rec) is None:
        raise PermissionDenied({"code": "CANT_DECIDE", "detail": CANT_DECIDE})
    try:
        if answer == YES:
            rec, role = work_deciding.assign(
                reader,
                pk,
                assignee_id=rec.suggested_assignee_id or reader.pk,
                today=today_for(reader.organisation),
            )
            action, extra = "work.recommendation_assign", {"task": rec.task_id}
            summary = f"Assigned to {rec.task.assignee.name}" if rec.task.assignee else "Assigned"
        else:
            rec, role = work_deciding.dismiss(
                reader, pk, reason=Recommendation.DismissReason.NOT_RELEVANT
            )
            action, extra = "work.recommendation_dismiss", {"reason": rec.dismiss_reason}
            summary = "Dismissed"
    except work_deciding.AlreadyDecided:
        return Outcome(ALREADY_DECIDED)
    except work_deciding.CantDecide:
        raise PermissionDenied({"code": "CANT_DECIDE", "detail": CANT_DECIDE}) from None
    audit.record(
        action,
        request=request,
        target=rec,
        target_repr=f"Recommendation {rec.pk}",
        metadata={"kind": rec.kind, "decided_as": role, "via": "mobile", **extra},
    )
    return Outcome(DONE, summary=summary)


def _bundle(reader, pk, answer, confirmed):
    bundle = bundle_for(reader, pk)  # 404 for one the reader may not read
    if bundle.status != AgentBundle.Status.WAITING:
        return Outcome(ALREADY_DECIDED)
    try:
        if answer == NO:
            bundle_run.reject_bundle(
                reader, pk, {"reason": AgentBundle.RejectReason.NOT_RELEVANT.value}
            )
            return Outcome(DONE, summary="Rejected")
        waiting = bundle.steps.filter(status=AgentAction.Status.PROPOSED).order_by("position")
        leaves = feed.leaving(waiting)
        if leaves and not confirmed:
            return Outcome(NEEDS_CONFIRMATION, confirm=leaves)
        # Yes is "all of it": every waiting step, as proposed.
        bundle_run.run_bundle(
            reader, pk, {"steps": [{"id": step.pk, "selected": True} for step in waiting]}
        )
    except bundle_run.Refused as refused:
        return Outcome("refused", refusal=(refused.status, refused.body))
    return Outcome(DONE, summary="Running")


def decide(reader, ref, answer, *, confirmed=False, request=None):
    """Answer `ref` with `answer`. Raises NotFound or PermissionDenied as the
    web's routes do; otherwise an `Outcome`."""
    parsed = feed.parse_ref(ref)
    if parsed is None:
        raise NotFound(NOT_FOUND)
    kind, pk = parsed
    if kind == feed.SUGGESTION:
        return _suggestion(reader, pk, answer, request)
    return _bundle(reader, pk, answer, confirmed)
