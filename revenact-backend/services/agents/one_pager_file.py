"""The customer one pager as a one-slide .pptx (meeting one pager spec,
2026-10-19): the stored snapshot drawn with python-pptx, in the portfolio
deck's look. Nothing is read again here. Names and reasons go in as plain
text runs: nothing in them is ever interpreted."""

from datetime import datetime
from decimal import Decimal, InvalidOperation

from pptx import Presentation
from pptx.util import Inches

from services.work.clock import zone_for

from .actions.one_pager import stored
from .portfolio_deck_file import (
    ACCENT,
    CONTENT_TYPE,
    DOWN,
    INK,
    LINE,
    MARGIN,
    MUTED,
    TALL,
    TILE,
    UP,
    WIDE,
    _box,
    _day,
    _money,
)

__all__ = ["CONTENT_TYPE", "render"]

COLUMN = (WIDE - 2 * MARGIN - Inches(0.4)) / 3
#: About how many 11pt characters fit on a column's line, and a line's height.
CHARS = 52
LINE_HEIGHT = Inches(0.2)


def _tile(slide, left, top, width, label, value, *, color=INK):
    shape = slide.shapes.add_shape(1, left, top, width, Inches(0.95))
    shape.fill.solid()
    shape.fill.fore_color.rgb = TILE
    shape.line.color.rgb = LINE
    _box(
        slide,
        left + Inches(0.15),
        top + Inches(0.08),
        width - Inches(0.3),
        Inches(0.3),
        label,
        size=11,
        color=MUTED,
    )
    _box(
        slide,
        left + Inches(0.15),
        top + Inches(0.38),
        width - Inches(0.3),
        Inches(0.5),
        value,
        size=20,
        bold=True,
        color=color,
    )


def _list(slide, left, top, width, height, heading, lines, empty):
    _box(slide, left, top, width, Inches(0.35), heading, size=14, bold=True, color=ACCENT)
    text = "\n".join(f"• {line}" for line in lines) if lines else empty
    _box(
        slide,
        left,
        top + Inches(0.4),
        width,
        height - Inches(0.4),
        text,
        size=11,
        color=INK if lines else MUTED,
    )


def _mrr(value, currency):
    try:
        return f"{currency} {Decimal(str(value)):,.0f} MRR"
    except (InvalidOperation, ValueError):
        return ""


def render(bundle, step):
    """(bytes, YYYY-MM-DD it was generated) of the stored page, or None."""
    from io import BytesIO

    page = stored(step)
    if page is None:
        return None
    currency = page.get("currency") or bundle.organisation.currency
    zone = zone_for(bundle.organisation)
    payload = step.payload if isinstance(step.payload, dict) else {}
    try:
        generated = datetime.fromisoformat(str(page.get("generated_at"))).astimezone(zone)
    except ValueError:
        generated = None
    try:
        starts = datetime.fromisoformat(str(payload.get("starts_at"))).astimezone(zone)
    except ValueError:
        starts = None
    name = (page.get("record") or {}).get("name") or "Customer"

    deck = Presentation()
    deck.slide_width, deck.slide_height = WIDE, TALL
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    band = slide.shapes.add_shape(1, 0, 0, WIDE, Inches(0.12))
    band.fill.solid()
    band.fill.fore_color.rgb = ACCENT
    band.line.fill.background()
    _box(
        slide,
        MARGIN,
        Inches(0.3),
        WIDE - 2 * MARGIN,
        Inches(0.6),
        f"{name}: one pager",
        size=26,
        bold=True,
    )
    meeting = str(payload.get("title") or "")
    sub = [meeting + (f", {starts:%a %d %b %Y %H:%M}" if starts else "") if meeting else ""]
    if page.get("owner"):
        sub.append(f"Owner {page['owner']}")
    sub.append(f"Prepared for {page.get('prepared_for') or ''}")
    if generated:
        sub.append(f"{generated:%d %b %Y %H:%M}")
    _box(
        slide,
        MARGIN,
        Inches(0.9),
        WIDE - 2 * MARGIN,
        Inches(0.35),
        " · ".join(s for s in sub if s),
        size=12,
        color=MUTED,
    )
    _box(
        slide,
        MARGIN,
        Inches(1.3),
        WIDE - 2 * MARGIN,
        Inches(0.6),
        page.get("summary") or "",
        size=13,
    )

    if page.get("empty"):
        data = BytesIO()
        deck.save(data)
        return data.getvalue(), (generated.date().isoformat() if generated else "")

    health = page.get("health") or {}
    renewal = page.get("renewal") or {}
    seats = page.get("seats") or {}
    top = Inches(2.0)
    width = (WIDE - 2 * MARGIN - Inches(0.6)) / 4
    color = (
        DOWN
        if health.get("direction") == "down"
        else UP
        if health.get("direction") == "up"
        else INK
    )
    trend = (
        f" (from {health['from']})"
        if health.get("from") and health.get("direction") != "flat"
        else ""
    )
    tiles = [
        ("Health", f"{health.get('score') or '-'}{trend}", color),
        ("ARR", _money(page.get("arr"), currency), INK),
        (
            "Renewal",
            f"{renewal.get('label')} ({renewal.get('days')} days)" if renewal else "None",
            INK,
        ),
        (
            "Seats in use",
            f"{seats.get('active')} of {seats.get('contracted')}"
            if seats.get("contracted")
            else "-",
            INK,
        ),
    ]
    for n, (label, value, tone) in enumerate(tiles):
        _tile(slide, MARGIN + n * (width + Inches(0.2)), top, width, label, value, color=tone)

    top = Inches(3.2)
    height = TALL - top - Inches(0.35)
    tickets = [
        f"{t.get('number') or 'Ticket'} ({t.get('priority')}, {t.get('days_open')} days): "
        f"{t.get('title')}"
        for t in page.get("tickets") or []
    ]
    deals = [
        f"{d.get('title')}: {d.get('stage')}, {_mrr(d.get('mrr'), currency)}"
        for d in page.get("deals") or []
    ]
    deals += [
        f"{'Won' if d.get('result') == 'won' else 'Lost'} {d.get('title')} "
        f"on {_day(d.get('closed_on'))}"
        for d in page.get("closed") or []
    ]
    risks = [r.get("text", "") for r in page.get("risks") or []]
    points = list(page.get("talking_points") or [])
    gap = Inches(0.2)
    # Deals follow the tickets in the first column, as far down as the tickets run.
    wrapped = sum(max(1, -(-len(line) // CHARS)) for line in tickets) or 1
    used = min(Inches(0.45) + wrapped * LINE_HEIGHT + gap, height / 2)
    _list(
        slide,
        MARGIN,
        top,
        COLUMN,
        used,
        "Open tickets",
        tickets,
        "No open High or Critical tickets.",
    )
    _list(
        slide, MARGIN, top + used, COLUMN, height - used, "Deals", deals, "No open or recent deals."
    )
    _list(slide, MARGIN + COLUMN + gap, top, COLUMN, height, "Risks", risks, "No risks found.")
    _list(slide, MARGIN + 2 * (COLUMN + gap), top, COLUMN, height, "Talking points", points, "-")

    data = BytesIO()
    deck.save(data)
    return data.getvalue(), (generated.date().isoformat() if generated else "")
