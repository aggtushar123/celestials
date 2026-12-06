"""The portfolio review deck (2026-10-18,
docs/superpowers/specs/2026-10-18-portfolio-review-deck-design.md): the prep a
"portfolio review" meeting gets (`meeting_prep`), the question it asks, and
the Portfolio Health & Renewals Brief, read as the person it is for:

- health changes over the last 30 days: each company's oldest snapshot in
  the window against today's score, with the records behind the move;
- renewals due in the next 90 days, with their health and ARR;
- renewal and expansion outcomes won or lost in the last 30 days, from the
  Pipelines book;
- the accounts that need attention, from the Overview's own rules.

Every figure is the platform's; the summary is written here from them, with
no model call."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from services.metrics.models import AgentAction

from . import meeting_prep

K = AgentAction.Kind
PHRASE = "portfolio review"
STEP_TITLE = "Create the portfolio deck"
BRIEF_TITLE = "Portfolio Health & Renewals Brief"
#: The look-back for health changes and outcomes, and the renewal look-ahead, in days.
BACK = 30
AHEAD = 90
#: A health move of at least this many points (of 10) is a change.
MOVE = Decimal("0.5")
#: Rows kept per list (totals count them all).
ROWS = 25
#: Reasons kept per company.
REASONS = 3
#: Days without contact that count as a reason.
QUIET_DAYS = 30
#: Seat use under this share counts as a reason.
LOW_SEATS = Decimal("0.6")
#: An outcome whose title holds this is a renewal; any other is an expansion.
RENEWAL_WORD = "renew"


def _clock(moment, zone):
    return moment.astimezone(zone).strftime("%H:%M")


def reason_for(title, starts_at, zone):
    return (
        f"{title} is {meeting_prep.day_word(starts_at, zone)} at {_clock(starts_at, zone)}. "
        f"The deck covers health changes over the last {BACK} days, renewals due in the "
        f"next {AHEAD} and the renewals and expansions won or lost."
    )


PREP = meeting_prep.Prep(
    phrase=PHRASE,
    kind=K.REPORT_PORTFOLIO,
    agent=AgentAction.Agent.CS,
    step_title=STEP_TITLE,
    target="portfolio_deck",
    reason=reason_for,
)


def question(step, now=None):
    """ "You have Monthly Customer Portfolio Review tomorrow at 10:00. Should I
    create the deck for it?" in the workspace's timezone."""
    from services.work.clock import zone_for

    payload = step.payload if isinstance(step.payload, dict) else {}
    title = str(payload.get("title") or "your portfolio review")
    try:
        starts = datetime.fromisoformat(str(payload.get("starts_at") or ""))
    except ValueError:
        return "Should I create the portfolio deck?"
    zone = zone_for(step.organisation)
    said = meeting_prep.day_word(starts, zone, now)
    first = meeting_prep.opening(payload, title, said, _clock(starts, zone))
    return f"{first} Should I create the deck for it?"


# --- what it reads -----------------------------------------------------------


def windows(organisation, now=None):
    """{"back": (from, to), "ahead": (from, to)} as dates in the workspace's timezone."""
    from services.work.clock import today_for

    today = today_for(organisation, now)
    return {
        "today": today,
        "back": (today - timedelta(days=BACK), today),
        "ahead": (today, today + timedelta(days=AHEAD)),
    }


def _book(reader):
    from services.customers.forecast import filtered_customers

    # SOC2:AUTH-02 the reader's own visible, live book (the dashboards' rule)
    return filtered_customers(reader, {})


def _outcomes(reader, organisation, start, end):
    from services.customers.models import Opportunity
    from services.pipelines_portfolio.book import scope
    from services.pipelines_portfolio.kinds import OPPORTUNITIES
    from services.work.clock import zone_for

    zone = zone_for(organisation)
    since = datetime.combine(start, time.min, tzinfo=zone)
    until = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone)
    # SOC2:AUTH-02 the Pipelines book's twice filter: only deals the reader may see
    return scope(reader, OPPORTUNITIES).filter(
        stage__in=Opportunity.CLOSED_STAGES,
        stage_changed_at__gte=since,
        stage_changed_at__lt=until,
    )


def counts(reader, organisation, now=None):
    """What a run would read now, counted (the step's preview)."""
    found = windows(organisation, now)
    book = _book(reader)
    start, end = found["ahead"]
    return {
        "accounts": book.count(),
        "renewals": book.filter(renewal_date__gte=start, renewal_date__lte=end).count(),
        "outcomes": _outcomes(reader, organisation, *found["back"]).count(),
    }


# --- the brief -----------------------------------------------------------------


def _money(value):
    return f"{Decimal(value or 0):.2f}"


def _score(value):
    return None if value is None else f"{Decimal(value):.1f}"


def _ref(customer):
    return {"type": "customer", "id": customer.pk, "name": customer.name}


def _record(opportunity):
    if opportunity.customer_id:
        return _ref(opportunity.customer)
    return {"type": "account", "id": opportunity.account_id, "name": opportunity.account.name}


def _plural(count, word, plural=None):
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def _first_snapshots(ids, start, end):
    """{customer id: its oldest snapshot in [start, end)}."""
    from services.customers.models import HealthSnapshot

    first = {}
    rows = HealthSnapshot.objects.filter(
        customer_id__in=ids, captured_on__gte=start, captured_on__lt=end
    ).order_by("customer_id", "captured_on", "id")
    for row in rows:
        first.setdefault(row.customer_id, row)
    return first


def _tickets(reader, ids):
    """{customer id: its open High/Critical tickets the reader may read, newest first}."""
    from services.attention.rules import support_tickets

    found = defaultdict(list)
    rows = (
        support_tickets(reader, ids)
        .prefetch_related("account__customers")
        .order_by("-opened_at", "-id")
    )
    for ticket in rows:
        targets = {ticket.customer_id} if ticket.customer_id else set()
        if ticket.account_id:
            targets |= {c.pk for c in ticket.account.customers.all()}
        for customer_id in targets & set(ids):
            found[customer_id].append(ticket)
    return found


def _category(record):
    return None if record.health_score is None else record.health_category


def _day(value):
    return f"{value:%d %b}".lstrip("0")


def _reasons(customer, *, today, zone, tickets, last_contact, lost, won, falling):
    """The records behind a company's health, each with its source, worst first."""
    out = []
    for ticket in tickets[:2]:
        out.append(
            {
                "text": f"{ticket.get_priority_display()} ticket open since "
                f"{_day(ticket.opened_at)}: {ticket.title}",
                "source": {
                    "type": "ticket",
                    "id": ticket.pk,
                    "label": ticket.ticket_number or f"Ticket {ticket.pk}",
                },
            }
        )
    for row in lost:
        out.append(
            {
                "text": f"Lost {row.title} on {_day(row.stage_changed_at.astimezone(zone))}",
                "source": {"type": "opportunity", "id": row.pk, "label": "Pipelines"},
            }
        )
    if last_contact is None:
        out.append({"text": "Never contacted", "source": {"type": "contact", "label": "Activity"}})
    elif (today - last_contact).days >= QUIET_DAYS:
        out.append(
            {
                "text": f"No contact in {(today - last_contact).days} days "
                f"(last {_day(last_contact)})",
                "source": {"type": "contact", "label": "Activity"},
            }
        )
    seats, contracted = customer.total_active_seats, customer.total_contracted_seats
    if seats is not None and contracted and Decimal(seats) / contracted < LOW_SEATS:
        share = round(100 * seats / contracted)
        out.append(
            {
                "text": f"Seat use {share}% ({seats} of {contracted} seats)",
                "source": {"type": "usage", "label": "Licence utilisation"},
            }
        )
    if customer.ai_pulse_value is not None and customer.ai_pulse_value <= 2:
        said = " ".join((customer.ai_pulse_reason or "").split())[:160]
        out.append(
            {
                "text": f"AI pulse {customer.ai_pulse_value}/5" + (f": {said}" if said else ""),
                "source": {"type": "pulse", "label": "AI pulse"},
            }
        )
    if not falling:
        good = [
            {
                "text": f"Won {row.title} on {_day(row.stage_changed_at.astimezone(zone))}",
                "source": {"type": "opportunity", "id": row.pk, "label": "Pipelines"},
            }
            for row in won
        ]
        if last_contact is not None and (today - last_contact).days < QUIET_DAYS:
            good.append(
                {
                    "text": f"Last contact {_day(last_contact)}",
                    "source": {"type": "contact", "label": "Activity"},
                }
            )
        if not tickets:
            good.append(
                {
                    "text": "No open High or Critical tickets",
                    "source": {"type": "ticket", "label": "Support"},
                }
            )
        out = good + out
    return out[:REASONS]


def _summary(totals, health, renewals, currency):
    """Two or three plain sentences, from the figures only."""
    said = []
    fell, rose = totals["declined"], totals["improved"]
    if fell or rose:
        line = (
            f"Over the last {BACK} days {_plural(fell, 'account')} fell in health and "
            f"{_plural(rose, 'account')} improved"
        )
        worst = next((row for row in health if row["direction"] == "down"), None)
        if worst:
            name = worst["record"]["name"]
            line += f"; the largest fall was {name} ({worst['from']} to {worst['to']})"
        said.append(line + ".")
    else:
        said.append(f"No account's health moved by {MOVE} or more over the last {BACK} days.")
    if totals["renewals_count"]:
        line = (
            f"{_plural(totals['renewals_count'], 'renewal')} worth {currency} "
            f"{Decimal(totals['renewals_arr']):,.0f} ARR fall due in the next {AHEAD} days"
        )
        risky = totals["renewals_at_risk"]
        line += f", {risky} of them not in good health." if risky else ", all in good health."
        nearest = renewals[0]
        first = _day(date.fromisoformat(nearest["renews_on"]))
        said.append(line + f" The first is {nearest['record']['name']} on {first}.")
    else:
        said.append(f"No renewals fall due in the next {AHEAD} days.")
    said.append(
        f"Renewals and expansions: {totals['won_count']} won ({currency} "
        f"{Decimal(totals['won_amount']):,.0f} MRR) and {totals['lost_count']} lost "
        f"({currency} {Decimal(totals['lost_amount']):,.0f} MRR)."
    )
    return " ".join(said)


def compute(reader, organisation, now=None):
    """The brief as a JSON-ready dict, read as `reader`."""
    from services.attention.rules import build_items
    from services.customers.contact import last_contact_by_customer
    from services.fx_rates.conversion import convert_to_org_currency, rates_for
    from services.work.clock import zone_for

    now = now or timezone.now()
    zone = zone_for(organisation)
    found = windows(organisation, now)
    today = found["today"]
    back_from, back_to = found["back"]
    ahead_from, ahead_to = found["ahead"]
    book = list(_book(reader).order_by("name", "id"))
    ids = [c.pk for c in book]
    by_id = {c.pk: c for c in book}
    rates = rates_for(organisation)

    def arr(customer):
        value = convert_to_org_currency(
            customer.arr_billed_at_account, customer.currency, organisation, rates=rates
        )
        return None if value is None else Decimal(value)

    outcomes = list(
        _outcomes(reader, organisation, back_from, back_to)
        .select_related("customer", "account")
        .order_by("-stage_changed_at", "id")
    )
    won_by, lost_by = defaultdict(list), defaultdict(list)
    for row in outcomes:
        target = won_by if row.stage == row.Stage.CLOSED_WON else lost_by
        if row.customer_id:
            target[row.customer_id].append(row)
    tickets = _tickets(reader, ids) if ids else {}
    contacts = last_contact_by_customer(ids) if ids else {}

    def reasons(customer, falling):
        return _reasons(
            customer,
            today=today,
            zone=zone,
            tickets=tickets.get(customer.pk, []),
            last_contact=contacts.get(customer.pk),
            lost=lost_by.get(customer.pk, []),
            won=won_by.get(customer.pk, []),
            falling=falling,
        )

    health = []
    for customer_id, snapshot in _first_snapshots(ids, back_from, back_to).items():
        customer = by_id[customer_id]
        if customer.health_score is None or snapshot.health_score is None:
            continue
        move = Decimal(customer.health_score) - Decimal(snapshot.health_score)
        if abs(move) < MOVE:
            continue
        falling = move < 0
        health.append(
            {
                "record": _ref(customer),
                "from": _score(snapshot.health_score),
                "to": _score(customer.health_score),
                "change": _score(move),
                "direction": "down" if falling else "up",
                "category_from": snapshot.health_category,
                "category_to": customer.health_category,
                "since": snapshot.captured_on.isoformat(),
                "reasons": reasons(customer, falling),
            }
        )
    health.sort(key=lambda row: (Decimal(row["change"]), row["record"]["name"]))

    renewals = []
    for customer in book:
        when = customer.renewal_date
        if when is None or not ahead_from <= when <= ahead_to:
            continue
        value = arr(customer)
        category = _category(customer)
        renewals.append(
            {
                "record": _ref(customer),
                "renews_on": when.isoformat(),
                "days": (when - today).days,
                "arr": None if value is None else _money(value),
                "health": _score(customer.health_score),
                "category": category,
                "owner": customer.owner.name if customer.owner_id else None,
                "reasons": [] if category == "good" else reasons(customer, falling=True),
            }
        )
    renewals.sort(key=lambda row: (row["renews_on"], row["record"]["name"]))

    def outcome_row(row):
        return {
            "id": row.pk,
            "name": row.title,
            "record": _record(row),
            "type": "renewal" if RENEWAL_WORD in row.title.lower() else "expansion",
            "result": "won" if row.stage == row.Stage.CLOSED_WON else "lost",
            "amount": _money(row.mrr),
            "closed_on": row.stage_changed_at.astimezone(zone).date().isoformat(),
        }

    won = [outcome_row(row) for row in outcomes if row.stage == row.Stage.CLOSED_WON]
    lost = [outcome_row(row) for row in outcomes if row.stage == row.Stage.CLOSED_LOST]

    attention = defaultdict(list)
    for item in sorted(
        build_items(reader, {}, today=today), key=lambda item: (-item["score"], item["key"])
    ):
        if item["customer_id"] in by_id:
            attention[item["customer_id"]].append(item)
    needs = []
    for customer_id, items in attention.items():
        customer = by_id[customer_id]
        value = arr(customer)
        needs.append(
            {
                "record": _ref(customer),
                "score": round(sum(item["score"] for item in items), 2),
                "arr": None if value is None else _money(value),
                "kinds": [item["kind"] for item in items],
                "reasons": [
                    {
                        "text": item["reason"],
                        "source": {"type": item["kind"], "label": "Needs attention"},
                    }
                    for item in items
                ]
                + reasons(customer, falling=True)[:1],
            }
        )
    needs.sort(key=lambda row: (-row["score"], row["record"]["name"]))

    def total(rows, key):
        return _money(sum((Decimal(row[key]) for row in rows if row[key] is not None), Decimal(0)))

    totals = {
        "accounts": len(book),
        "book_arr": _money(sum((arr(c) or Decimal(0) for c in book), Decimal(0))),
        "declined": sum(1 for row in health if row["direction"] == "down"),
        "improved": sum(1 for row in health if row["direction"] == "up"),
        "renewals_count": len(renewals),
        "renewals_arr": total(renewals, "arr"),
        "renewals_at_risk": sum(1 for row in renewals if row["category"] != "good"),
        "won_count": len(won),
        "won_amount": total(won, "amount"),
        "lost_count": len(lost),
        "lost_amount": total(lost, "amount"),
        "attention_count": len(needs),
    }
    currency = organisation.currency
    return {
        "title": BRIEF_TITLE,
        "currency": currency,
        "generated_at": now.isoformat(),
        "prepared_for": reader.name,
        "back": {"from": back_from.isoformat(), "to": back_to.isoformat()},
        "ahead": {"from": ahead_from.isoformat(), "to": ahead_to.isoformat()},
        "totals": totals,
        "summary": _summary(totals, health, renewals, currency),
        "health": health[:ROWS],
        "renewals": renewals[:ROWS],
        "won": won[:ROWS],
        "lost": lost[:ROWS],
        "attention": needs[:ROWS],
    }
