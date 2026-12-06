"""The Portfolio Health & Renewals Brief as a .pptx (portfolio review deck
spec §5): the stored snapshot drawn with python-pptx. Nothing is read again
here, so the deck shows exactly what the step stored when it ran. Names and
reasons go in as plain text runs: nothing in them is ever interpreted."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from services.work.clock import zone_for

from .actions.portfolio_deck import stored

CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
INK = RGBColor(0x1F, 0x24, 0x2E)
MUTED = RGBColor(0x5B, 0x63, 0x70)
LINE = RGBColor(0xE3, 0xE6, 0xEB)
ACCENT = RGBColor(0x2E, 0x5B, 0xFF)
DOWN = RGBColor(0xB4, 0x23, 0x18)
UP = RGBColor(0x1E, 0x7B, 0x46)
TILE = RGBColor(0xF4, 0xF6, 0xF9)
#: Ships with PowerPoint, Keynote and Google Slides, so the deck looks the same everywhere.
FONT = "Arial"
WIDE, TALL = Inches(13.333), Inches(7.5)
MARGIN = Inches(0.6)
#: Table rows per slide; longer lists continue on the next slide.
PER_SLIDE = 6
#: Characters XML 1.0 refuses (python-pptx would write them as "_x0007_").
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _day(value):
    try:
        return date.fromisoformat(str(value)).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return ""


def _money(value, currency):
    if value is None:
        return "Unknown"
    try:
        return f"{currency} {Decimal(str(value)):,.0f}"
    except (InvalidOperation, ValueError):
        return "Unknown"


def _reasons(reasons):
    lines = []
    for reason in reasons or []:
        label = (reason.get("source") or {}).get("label")
        lines.append(f"{reason.get('text', '')}" + (f" [{label}]" if label else ""))
    return "\n".join(lines) or "-"


def _text(frame, text, *, size=14, bold=False, color=INK, align=None):
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.text = ""
    # Synced text (a ticket title, an AI pulse reason) may hold a control character.
    for n, line in enumerate(_CONTROL.sub("", str(text)).split("\n")):
        if n:
            paragraph = frame.add_paragraph()
        run = paragraph.add_run()
        run.text = line
        run.font.name = FONT
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color
        if align is not None:
            paragraph.alignment = align
    return frame


def _box(slide, left, top, width, height, text, **style):
    shape = slide.shapes.add_textbox(left, top, width, height)
    _text(shape.text_frame, text, **style)
    return shape


def _slide(deck, title, subtitle=""):
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    _box(slide, MARGIN, Inches(0.35), WIDE - 2 * MARGIN, Inches(0.6), title, size=26, bold=True)
    if subtitle:
        _box(
            slide,
            MARGIN,
            Inches(0.95),
            WIDE - 2 * MARGIN,
            Inches(0.4),
            subtitle,
            size=13,
            color=MUTED,
        )
    return slide


def _table(slide, headers, rows, widths, *, colors=None):
    top = Inches(1.5)
    height = TALL - top - Inches(0.5)
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), MARGIN, top, sum(widths), height)
    table = shape.table
    for n, width in enumerate(widths):
        table.columns[n].width = width
    for n, header in enumerate(headers):
        cell = table.cell(0, n)
        cell.fill.solid()
        cell.fill.fore_color.rgb = INK
        _text(cell.text_frame, header, size=12, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
    for r, row in enumerate(rows, start=1):
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if r % 2 else TILE
            color = (colors or {}).get((r - 1, c), INK)
            _text(cell.text_frame, value, size=11, color=color)
    return table


def _section(
    deck, title, subtitle, headers, rows, widths, *, colors=None, empty="None in this period."
):
    """One table, continued over as many slides as it needs."""
    if not rows:
        slide = _slide(deck, title, subtitle)
        _box(
            slide, MARGIN, Inches(1.6), WIDE - 2 * MARGIN, Inches(0.6), empty, size=16, color=MUTED
        )
        return
    pages = [rows[i : i + PER_SLIDE] for i in range(0, len(rows), PER_SLIDE)]
    for page_no, page in enumerate(pages):
        first = page_no * PER_SLIDE
        said = subtitle if page_no == 0 else f"{subtitle} (continued)"
        page_colors = {
            (r - first, c): color
            for (r, c), color in (colors or {}).items()
            if first <= r < first + len(page)
        }
        _table(_slide(deck, title, said), headers, page, widths, colors=page_colors)


def _tile(slide, left, top, label, value, meta):
    width, height = Inches(2.85), Inches(1.6)
    shape = slide.shapes.add_shape(1, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = TILE
    shape.line.color.rgb = LINE
    shape.shadow.inherit = False
    _box(
        slide,
        left + Inches(0.2),
        top + Inches(0.12),
        width - Inches(0.4),
        Inches(0.4),
        label,
        size=12,
        color=MUTED,
    )
    _box(
        slide,
        left + Inches(0.2),
        top + Inches(0.45),
        width - Inches(0.4),
        Inches(0.6),
        value,
        size=30,
        bold=True,
    )
    _box(
        slide,
        left + Inches(0.2),
        top + Inches(1.08),
        width - Inches(0.4),
        Inches(0.4),
        meta,
        size=11,
        color=MUTED,
    )


def render(bundle, step):
    """(bytes, YYYY-MM-DD it was generated) of the stored brief's deck, or
    None when there is none (not run, or discarded)."""
    report = stored(step)
    if report is None:
        return None
    currency = report.get("currency") or bundle.organisation.currency
    totals = report.get("totals") or {}
    back, ahead = report.get("back") or {}, report.get("ahead") or {}
    payload = step.payload if isinstance(step.payload, dict) else {}
    zone = zone_for(bundle.organisation)
    try:
        generated = datetime.fromisoformat(str(report.get("generated_at"))).astimezone(zone)
    except ValueError:
        generated = None
    try:
        starts = datetime.fromisoformat(str(payload.get("starts_at"))).astimezone(zone)
    except ValueError:
        starts = None
    window = f"Last {_day(back.get('from'))} to {_day(back.get('to'))}"
    look_ahead = f"Renewals {_day(ahead.get('from'))} to {_day(ahead.get('to'))}"

    deck = Presentation()
    deck.slide_width, deck.slide_height = WIDE, TALL

    cover = deck.slides.add_slide(deck.slide_layouts[6])
    band = cover.shapes.add_shape(1, 0, 0, Inches(0.35), TALL)
    band.fill.solid()
    band.fill.fore_color.rgb = ACCENT
    band.line.fill.background()
    _box(
        cover,
        Inches(1.0),
        Inches(2.2),
        Inches(11),
        Inches(1.0),
        report.get("title", ""),
        size=40,
        bold=True,
    )
    meeting = payload.get("title") or ""
    when = f"{starts:%A %d %b %Y, %H:%M}" if starts else ""
    _box(
        cover,
        Inches(1.0),
        Inches(3.3),
        Inches(11),
        Inches(0.6),
        " · ".join(p for p in (meeting, when) if p),
        size=20,
        color=MUTED,
    )
    _box(
        cover,
        Inches(1.0),
        Inches(4.2),
        Inches(11),
        Inches(1.2),
        f"Prepared for {report.get('prepared_for', '')} · {bundle.organisation.name}\n"
        f"{window} · {look_ahead}\n"
        + (f"Generated {generated:%d %b %Y, %H:%M} from Alfred records" if generated else ""),
        size=14,
        color=MUTED,
    )

    book_arr = _money(totals.get("book_arr"), currency)
    glance = _slide(
        deck, "At a glance", f"{totals.get('accounts', 0)} accounts in the book · {book_arr} ARR"
    )
    tiles = (
        ("Health fell", str(totals.get("declined", 0)), f"{totals.get('improved', 0)} improved"),
        (
            "Renewals in 90 days",
            str(totals.get("renewals_count", 0)),
            f"{_money(totals.get('renewals_arr'), currency)} ARR",
        ),
        ("Renewals at risk", str(totals.get("renewals_at_risk", 0)), "Not in good health"),
        (
            "Won / lost",
            f"{totals.get('won_count', 0)} / {totals.get('lost_count', 0)}",
            f"{_money(totals.get('won_amount'), currency)} won MRR",
        ),
    )
    for n, (label, value, meta) in enumerate(tiles):
        _tile(glance, MARGIN + n * Inches(3.05), Inches(1.6), label, value, meta)
    _box(
        glance,
        MARGIN,
        Inches(3.6),
        WIDE - 2 * MARGIN,
        Inches(2.6),
        report.get("summary", ""),
        size=16,
    )

    health = report.get("health") or []
    _section(
        deck,
        "Customer health changes",
        f"{window} · each account's earliest snapshot in the window against today's score",
        ["Account", "Health", "Change", "Why (source)"],
        [
            [
                row["record"]["name"],
                f"{row['from']} to {row['to']}",
                row["change"],
                _reasons(row.get("reasons")),
            ]
            for row in health
        ],
        [Inches(2.6), Inches(1.6), Inches(1.1), Inches(6.83)],
        colors={(r, 2): DOWN if row["direction"] == "down" else UP for r, row in enumerate(health)},
        empty="No account's health moved by half a point or more in this window.",
    )
    renewals = report.get("renewals") or []
    _section(
        deck,
        "Renewals due in the next 90 days",
        look_ahead,
        ["Account", "Renews", "ARR", "Health", "Why it needs care (source)"],
        [
            [
                row["record"]["name"],
                f"{_day(row['renews_on'])} ({row['days']} days)",
                _money(row.get("arr"), currency),
                f"{row.get('health') or '-'} {(row.get('category') or '').capitalize()}".strip(),
                _reasons(row.get("reasons")) if row.get("reasons") else "In good health",
            ]
            for row in renewals
        ],
        [Inches(2.4), Inches(1.9), Inches(1.6), Inches(1.4), Inches(4.83)],
        colors={(r, 3): DOWN for r, row in enumerate(renewals) if row.get("category") == "poor"},
        empty="No renewals fall due in the next 90 days.",
    )
    outcomes = (report.get("won") or []) + (report.get("lost") or [])
    _section(
        deck,
        "Renewal and expansion outcomes",
        f"{window} · closed in the Pipelines book",
        ["Opportunity", "Account", "Type", "Result", "MRR", "Closed"],
        [
            [
                row["name"],
                row["record"]["name"],
                row["type"].capitalize(),
                row["result"].capitalize(),
                _money(row["amount"], currency),
                _day(row["closed_on"]),
            ]
            for row in outcomes
        ],
        [Inches(3.4), Inches(2.4), Inches(1.4), Inches(1.2), Inches(1.9), Inches(1.83)],
        colors={(r, 3): UP if row["result"] == "won" else DOWN for r, row in enumerate(outcomes)},
        empty="No renewals or expansions were won or lost in this window.",
    )
    attention = report.get("attention") or []
    _section(
        deck,
        "Accounts that need attention",
        "Ranked by ARR at stake and urgency, from the Overview's Needs attention rules",
        ["Account", "ARR", "Why (source)"],
        [
            [row["record"]["name"], _money(row.get("arr"), currency), _reasons(row.get("reasons"))]
            for row in attention
        ],
        [Inches(2.8), Inches(1.8), Inches(7.53)],
        empty="Nothing needs attention right now.",
    )

    method = _slide(deck, "Sources and method")
    _box(
        method,
        MARGIN,
        Inches(1.3),
        WIDE - 2 * MARGIN,
        Inches(5.5),
        "Health: today's score (the health rubric) against each account's earliest health "
        "snapshot in the last 30 days; a move of half a point or more counts.\n"
        "Reasons: open High or Critical tickets, renewals and expansions lost or won, days "
        "since the last contact, seat use and the AI pulse, each from its own record.\n"
        "Renewals: the renewal date on each account, with ARR in the workspace currency.\n"
        "Outcomes: opportunities closed won or lost in the last 30 days in the Pipelines book; "
        "a title naming a renewal is a renewal, any other an expansion. Amounts are MRR.\n"
        "Needs attention: the Overview's renewal, risk, going quiet, support and anomaly rules.\n"
        f"Everything is read as {report.get('prepared_for', '')} may see it; "
        "no figure is typed in by hand.",
        size=15,
        color=INK,
        align=PP_ALIGN.LEFT,
    )

    out = BytesIO()
    deck.save(out)
    day = generated.date().isoformat() if generated else "brief"
    return out.getvalue(), day
