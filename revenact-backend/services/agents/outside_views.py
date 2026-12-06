"""GET /api/v1/agents/bundles/<id>/steps/<step_id>/options/<list>/ (agent
bundles D3 contract §5.2): 404 for a bundle the reader may not read, 403
for a step they may not run, 409 unless the step can still be edited."""

from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit
from services.metrics.models import AgentAction

from .actions.jira_issues import DEFAULT_TYPE
from .bundle_payloads import bundle_for, bundle_payload, no_such_bundle
from .bundle_run import CANT_CHANGE, STEP_NOT_WAITING, Refused, cant_run_step, conflict
from .bundles import settle_stuck
from .deciding import locked, may_decide
from .kinds import StepFailed
from .models import AgentBundle
from .outside import gates, jira_projects, options, seats, tools

S = AgentAction.Status
K = AgentAction.Kind


class StepOptionsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk, step_pk, name):
        bundle = settle_stuck(bundle_for(request.user, pk))
        step = (
            bundle.steps.select_related("organisation", "customer", "account", "bundle")
            .filter(pk=step_pk)
            .first()
        )
        if step is None:
            raise no_such_bundle()
        # SOC2:AUTH-02 only a reader who may run the step reads the tool's lists for it
        if not may_decide(request.user, step):
            refused = cant_run_step(step)
            return Response(refused.body, status=refused.status)
        editable = step.status == S.PROPOSED or (
            step.status == S.FAILED and bundle.status != AgentBundle.Status.RUNNING
        )
        if not editable:
            return Response({"code": "STEP_NOT_WAITING", "detail": STEP_NOT_WAITING}, status=409)
        try:
            body = options.options(
                step,
                request.user,
                name,
                project=request.query_params.get("project", ""),
                query=request.query_params.get("query", ""),
                live=request.query_params.get("live") == "1",
                issue_type=request.query_params.get("issue_type", ""),
            )
        except options.Refusal as refused:
            return Response(refused.body, status=refused.status)
        return Response(body)


class StepJiraProjectView(APIView):
    """POST /api/v1/agents/bundles/<id>/steps/<step_id>/jira-project/: a new
    Jira Software project, made in Jira as the runner (their link or the
    connection), becomes the `jira.create` step's project. Body `{name, key}`;
    201 `{"bundle": Bundle}`. 404, 403 CANT_RUN_STEP, the bundle's 409s,
    409 STEP_NOT_WAITING, 409 PROJECT_SET, 409 TOOL_BLOCKED, 400, 403
    CANT_CREATE_PROJECT, 502 JIRA_REFUSED / JIRA_UNCONFIRMED; each re-checked
    under the lock once Jira made the project."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=inline_serializer(
            "StepJiraProject",
            {"name": serializers.CharField(), "key": serializers.CharField()},
        ),
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, pk, step_pk):
        try:
            bundle = create_project(request.user, pk, step_pk, request.data, request=request)
        except Refused as refused:
            return Response(refused.body, status=refused.status)
        return Response({"bundle": bundle_payload(bundle, request.user)}, status=201)


NAME_NEEDED = "Name the project, up to 80 characters."
PROJECT_SET = "This step already has a Jira project."
KEY_NEEDED = "Use 2 to 10 capital letters or digits, starting with a letter."
FIELDS = {"name", "key"}


def _body(data):
    """(name, key) or Refused(400). SOC2:API-01 only `name` and `key`, checked."""
    data = data if isinstance(data, dict) else {}
    errors = {field: [CANT_CHANGE] for field in data if field not in FIELDS}
    name = data.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > jira_projects.NAME_LIMIT:
        errors["name"] = [NAME_NEEDED]
    key = data.get("key")
    if not isinstance(key, str) or not jira_projects.KEY.match(key):
        errors["key"] = [KEY_NEEDED]
    if errors:
        raise Refused(400, errors)
    return name, key


def _not_waiting():
    return Refused(409, {"code": "STEP_NOT_WAITING", "detail": STEP_NOT_WAITING})


def _waiting(bundle, step, reader, now):
    """The refusal for a step whose project can't be set now, else None:
    the bundle's conflict (a proposed step's), not waiting, already set."""
    if step.status != S.FAILED:
        refused = conflict(bundle, reader, now)
        if refused is not None:
            return refused
    editable = step.status == S.PROPOSED or (
        step.status == S.FAILED and bundle.status != AgentBundle.Status.RUNNING
    )
    if not editable:
        return _not_waiting()
    payload = step.payload if isinstance(step.payload, dict) else {}
    if payload.get("project"):
        return Refused(409, {"code": "PROJECT_SET", "detail": PROJECT_SET})
    return None


def _audit(request, reader, organisation, step, connector, seat, key, outcome, **more):
    """SOC2:LOG-01 every attempt that reached the seat: ids, the key, `as`
    and the outcome only, never the project's name. Written outside any
    rolled-back block."""
    audit.record(
        "jira.project_created",
        request=request,
        actor=reader,
        organisation=organisation,
        target=step,
        target_repr=f"Action {step.pk}",
        outcome="success" if outcome == "ok" else "failure",
        metadata={
            "bundle": step.bundle_id,
            "step": step.pk,
            "connector": connector.pk,
            "key": key,
            "as": seats.as_of(seat),
            "outcome": outcome,
            **more,
        },
    )


def create_project(reader, pk, step_pk, data, *, request=None):
    bundle = settle_stuck(bundle_for(reader, pk))
    step = (
        bundle.steps.select_related("organisation", "customer", "account", "bundle")
        .filter(pk=step_pk, kind=K.JIRA_CREATE)
        .first()
    )
    if step is None:
        raise no_such_bundle()
    # SOC2:AUTH-02 only a reader who may run the step makes its project
    if not may_decide(reader, step):
        raise cant_run_step(step)
    refused = _waiting(bundle, step, reader, timezone.now())
    if refused is not None:
        raise refused
    # SOC2:AUTH-02 the tool's gate: a read-only or unusable connection makes nothing
    stop = gates.blocked(step, reader)
    if stop is not None:
        raise Refused(409, {"code": "TOOL_BLOCKED", "detail": stop.sentence, "link": stop.link})
    name, key = _body(data)
    connector = gates.connector_of(step)
    try:
        seat = seats.for_step(connector, reader)
    except StepFailed as exc:
        raise Refused(409, {"code": "TOOL_BLOCKED", "detail": exc.detail, "link": None}) from None
    said = (request, reader, bundle.organisation, step, connector, seat)
    # SOC2:AUTH-02 the connection's account makes a project only for an integrations manager
    if not jira_projects.may_create(seat, reader):
        _audit(*said, key, "cant_create")
        raise Refused(
            403, {"code": "CANT_CREATE_PROJECT", "detail": jira_projects.CANT_CREATE_CONNECTION}
        )
    try:
        made = tools.current().jira.create_project(connector, key=key, name=name, seat=seat)
    except (tools.Refused, tools.Unconfirmed) as exc:
        outcome, refused = _jira_refusal(exc)
        if outcome != "cant_create":
            # It may have been made, or a key was taken: the next read asks Jira.
            jira_projects.forget(connector, seat, keys=(key,))
        _audit(*said, key, outcome)
        raise refused from None
    jira_projects.forget(connector, seat, keys=(made, key))
    try:
        bundle = _set(reader, pk, step.pk, made)
    except Refused:
        # Jira made it; the step changed meanwhile and keeps what it has.
        _audit(*said, made, "ok", step_set=False)
        raise
    _audit(*said, made, "ok", step_set=True)
    return bundle


def _jira_refusal(exc):
    """(the audit's outcome, the answer) for Jira's refusal of the create."""
    if isinstance(exc, tools.CantCreateProject):
        return "cant_create", Refused(403, {"code": "CANT_CREATE_PROJECT", "detail": exc.sentence})
    if isinstance(exc, tools.ProjectTaken):
        return "taken", Refused(400, {exc.field: [exc.sentence]})
    if isinstance(exc, tools.Unconfirmed):
        return "unconfirmed", Refused(502, {"code": "JIRA_UNCONFIRMED", "detail": exc.sentence})
    return "refused", Refused(502, {"code": "JIRA_REFUSED", "detail": exc.sentence})


def _set(reader, pk, step_pk, made):
    """The made project on the step, everything re-checked under the lock."""
    now = timezone.now()
    with transaction.atomic():
        try:
            bundle = bundle_for(reader, pk, lock=True)
            fresh = locked(step_pk)
        except NotFound:
            raise _not_waiting() from None
        # SOC2:AUTH-02 re-checked under the lock: rights can change after the first read
        if not may_decide(reader, fresh):
            raise cant_run_step(fresh)
        refused = _waiting(bundle, fresh, reader, now)
        if refused is not None:
            raise refused
        payload = fresh.payload if isinstance(fresh.payload, dict) else {}
        kept = payload.get("issue_type") or {}
        # Another project: its type is resolved again by name (D3-6).
        fresh.payload = {
            **payload,
            "project": made,
            "issue_type": {"id": "", "name": kept.get("name") or DEFAULT_TYPE},
        }
        fresh.edited_at = now
        fresh.save(update_fields=["payload", "edited_at"])
        bundle.edited_at, bundle.edited_by = now, reader
        bundle.save(update_fields=["edited_at", "edited_by", "updated_at"])
    return bundle
