"""The customer one pager (owner, 2026-10-19,
docs/superpowers/specs/2026-10-19-meeting-one-pager-design.md): the prep a
meeting gets when its title or description asks for a "one pager"
(`meeting_prep`), the question it asks, and the page itself, read as the
person it is for, about the meeting's customer:

- health now and 30 days ago, ARR, renewal, seat use, last contact;
- open tickets and open deals the reader may see, and deals won or lost lately;
- the risks behind the health (the portfolio brief's own reasons);
- talking points, written from those figures.

Every figure is the platform's; the summary and talking points are written
here from them, with no model call."""

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from services.metrics.models import AgentAction

from . import meeting_prep, portfolio_review

K = AgentAction.Kind
PHRASE = "one pager"
STEP_TITLE = "Prepare the one pager"
PAGE_TITLE = "Customer one pager"
#: The look-back for the health move and closed deals, in days.
BACK = 30
#: A renewal this close is a talking point.
RENEWAL_SOON = 90
#: Rows kept per list.
ROWS = 5
TALKING_POINTS = 5


def _clock(moment, zone):
    return moment.astimezone(zone).strftime("%H:%M")


def reason_for(title, starts_at, zone):
    return (
        f"{title} is {meeting_prep.day_word(starts_at, zone)} at {_clock(starts_at, zone)}. "
        "The one pager covers the customer's health, ARR and renewal, open tickets and deals, "
        "the risks and talking points."
    )


PREP = meeting_prep.Prep(
    phrase=PHRASE,
    also=("one-pager", "onepager", "1 pager", "1-pager"),
    kind=K.REPORT_ONEPAGER,
    agent=AgentAction.Agent.CS,
    step_title=STEP_TITLE,
    target="one_pager",
    reason=reason_for,
    on_record=True,
)


def _record_name(step):
    payload = step.payload if isinstance(step.payload, dict) else {}
    record = payload.get("record") if isinstance(payload.get("record"), dict) else {}
    return str(record.get("name") or "the customer")


def question(step, now=None):
    """ "Jesh asked you to prepare for Twilio QBR tomorrow at 10:00. Should I
    prepare the one pager on Twilio?" in the workspace's timezone."""
    from services.work.clock import zone_for

    payload = step.payload if isinstance(step.payload, dict) else {}
    name = _record_name(step)
    title = str(payload.get("title") or "your meeting")
    try:
        starts = datetime.fromisoformat(str(payload.get("starts_at") or ""))
    except ValueError:
        return f"Should I prepare the one pager on {name}?"
    zone = zone_for(step.organisation)
    said = meeting_prep.day_word(starts, zone, now)
    first = meeting_prep.opening(payload, title, said, _clock(starts, zone))
    return f"{first} Should I prepare the one pager on {name}?"


# --- what it reads -----------------------------------------------------------


def customer_of(record):
    """The customer a one pager reads: the record, or an account's first customer."""
    from services.customers.models import Customer

    if isinstance(record, Customer):
        return record
    return record.customers.order_by("pk").first()


def _deals(reader, customer):
    from services.pipelines_portfolio.book import scope
    from services.pipelines_portfolio.kinds import OPPORTUNITIES

    # SOC2:AUTH-02 the Pipelines book's twice filter: only deals the reader may see
    return scope(reader, OPPORTUNITIES).filter(customer=customer)


def counts(reader, record):
    """What a run would read now, counted (the step's preview)."""
    from services.attention.rules import support_tickets
    from services.customers.models import Opportunity

    customer = customer_of(record)
    if customer is None:
        return {"tickets": 0, "deals": 0}
    return {
        "tickets": support_tickets(reader, [customer.pk]).count(),
        "deals": _deals(reader, customer).exclude(stage__in=Opportunity.CLOSED_STAGES).count(),
    }


# --- the page -----------------------------------------------------------------


def _money(value):
    return None if value is None else f"{Decimal(value):.2f}"


def _score(value):
    return None if value is None else f"{Decimal(value):.1f}"


def _date(value, zone):
    """A ticket's opening day: it is a date, or a moment read in the workspace's zone."""
    return value.astimezone(zone).date() if isinstance(value, datetime) else value


def _day(value):
    return f"{value:%d %b}".lstrip("0")


def _points(*, name, health, renewal, tickets, deals, last_contact_days, currency):
    """What to raise, from the figures only, the most pressing first."""
    out = []
    if renewal and renewal["days"] is not None and 0 <= renewal["days"] <= RENEWAL_SOON:
        out.append(f"Confirm the renewal due on {renewal['label']} ({renewal['days']} days away).")
    if health["direction"] == "down":
        out.append(
            f"Address the fall in health from {health['from']} to {health['score']} "
            f"over the last {BACK} days."
        )
    for ticket in tickets[:2]:
        out.append(f"Give an update on {ticket['number'] or 'the ticket'}: {ticket['title']}.")
    for deal in deals[:1]:
        out.append(
            f"Move {deal['title']} forward ({deal['stage']}, "
            f"{currency} {Decimal(deal['mrr']):,.0f} MRR)."
        )
    if last_contact_days is None:
        out.append(f"Set up a regular contact with {name}: there is none on record.")
    elif last_contact_days >= portfolio_review.QUIET_DAYS:
        out.append(f"Re-establish contact: the last was {last_contact_days} days ago.")
    if not out:
        out.append(f"Review what is going well with {name} and agree the next steps.")
    return out[:TALKING_POINTS]


def _summary(name, health, arr, renewal, tickets, deals, currency):
    said = []
    if health["score"] is not None:
        line = f"{name}'s health is {health['score']} ({health['category'] or 'unscored'})"
        if health["from"] is not None and health["direction"] != "flat":
            word = "down" if health["direction"] == "down" else "up"
            line += f", {word} from {health['from']} {BACK} days ago"
        said.append(line + ".")
    else:
        said.append(f"{name} has no health score yet.")
    money = f"{currency} {Decimal(arr):,.0f} ARR" if arr is not None else "no ARR on record"
    if renewal:
        said.append(f"It brings {money} and renews on {renewal['label']}.")
    else:
        said.append(f"It brings {money}, with no renewal date on record.")
    said.append(
        f"{len(tickets)} open High or Critical "
        f"{'ticket' if len(tickets) == 1 else 'tickets'} and {len(deals)} open "
        f"{'deal' if len(deals) == 1 else 'deals'}."
    )
    return " ".join(said)


def compute(reader, record, organisation, now=None):
    """The one pager as a JSON-ready dict, read as `reader`, about `record`."""
    from services.customers.contact import last_contact_by_customer
    from services.customers.models import Opportunity
    from services.fx_rates.conversion import convert_to_org_currency, rates_for
    from services.work.clock import today_for, zone_for

    now = now or timezone.now()
    zone = zone_for(organisation)
    today = today_for(organisation, now)
    currency = organisation.currency
    customer = customer_of(record)
    ref = {
        "type": "account" if customer is not record else "customer",
        "id": record.pk,
        "name": record.name,
    }
    page = {
        "title": PAGE_TITLE,
        "currency": currency,
        "generated_at": now.isoformat(),
        "prepared_for": reader.name,
        "record": ref,
    }
    if customer is None:
        return {**page, "empty": True, "summary": f"{record.name} has no customer on record."}

    start = today - timedelta(days=BACK)
    first = portfolio_review._first_snapshots([customer.pk], start, today).get(customer.pk)
    score = customer.health_score
    before = first.health_score if first is not None else None
    if score is None or before is None:
        direction = "flat"
    else:
        move = Decimal(score) - Decimal(before)
        direction = (
            "down"
            if move <= -portfolio_review.MOVE
            else "up"
            if move >= portfolio_review.MOVE
            else "flat"
        )
    health = {
        "score": _score(score),
        "category": None if score is None else customer.health_category,
        "from": _score(before),
        "direction": direction,
    }
    value = convert_to_org_currency(
        customer.arr_billed_at_account,
        customer.currency,
        organisation,
        rates=rates_for(organisation),
    )
    arr = None if value is None else _money(value)
    renewal = None
    if customer.renewal_date is not None:
        renewal = {
            "on": customer.renewal_date.isoformat(),
            "label": _day(customer.renewal_date),
            "days": (customer.renewal_date - today).days,
        }
    last = last_contact_by_customer([customer.pk]).get(customer.pk)
    last_days = None if last is None else (today - last).days

    open_tickets = portfolio_review._tickets(reader, [customer.pk]).get(customer.pk, [])
    tickets = [
        {
            "id": t.pk,
            "number": t.ticket_number or "",
            "title": t.title,
            "priority": t.get_priority_display(),
            "days_open": (today - _date(t.opened_at, zone)).days if t.opened_at else None,
        }
        for t in open_tickets[:ROWS]
    ]
    deals = [
        {
            "id": d.pk,
            "title": d.title,
            "stage": d.get_stage_display(),
            "mrr": _money(d.mrr),
        }
        for d in _deals(reader, customer)
        .exclude(stage__in=Opportunity.CLOSED_STAGES)
        .order_by("-mrr", "id")[:ROWS]
    ]
    since = datetime.combine(start, time.min, tzinfo=zone)
    closed = [
        {
            "id": d.pk,
            "title": d.title,
            "result": "won" if d.stage == d.Stage.CLOSED_WON else "lost",
            "mrr": _money(d.mrr),
            "closed_on": d.stage_changed_at.astimezone(zone).date().isoformat(),
        }
        for d in _deals(reader, customer)
        .filter(stage__in=Opportunity.CLOSED_STAGES, stage_changed_at__gte=since)
        .order_by("-stage_changed_at", "id")[:ROWS]
    ]
    lost = [
        d
        for d in _deals(reader, customer).filter(
            stage=Opportunity.Stage.CLOSED_LOST, stage_changed_at__gte=since
        )
    ]
    won = [
        d
        for d in _deals(reader, customer).filter(
            stage=Opportunity.Stage.CLOSED_WON, stage_changed_at__gte=since
        )
    ]
    risks = portfolio_review._reasons(
        customer,
        today=today,
        zone=zone,
        tickets=open_tickets,
        last_contact=last,
        lost=lost,
        won=won,
        falling=True,
    )
    return {
        **page,
        "empty": False,
        "owner": customer.owner.name if customer.owner_id else None,
        "health": health,
        "arr": arr,
        "renewal": renewal,
        "seats": {
            "active": customer.total_active_seats,
            "contracted": customer.total_contracted_seats,
        },
        "last_contact": None if last is None else last.isoformat(),
        "last_contact_days": last_days,
        "tickets": tickets,
        "deals": deals,
        "closed": closed,
        "risks": risks,
        "talking_points": _points(
            name=record.name,
            health=health,
            renewal=renewal,
            tickets=tickets,
            deals=deals,
            last_contact_days=last_days,
            currency=currency,
        ),
        "summary": _summary(record.name, health, arr, renewal, tickets, deals, currency),
    }
