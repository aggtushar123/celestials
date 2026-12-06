"""A tenant's own health scorecards, and the frozen copies that scored a book.

Four tables, in two pairs. `Rubric` and `RubricComponent` are the **working**
definition — what an admin edits, and what the preview scores against.
`RubricVersion` and `RubricVersionComponent` are an **immutable copy** taken on
publish, and they are what a score points at. Editing never touches a version,
so a chart drawn from last quarter's snapshots keeps saying what it said
(spec HR-7).

Two tables rather than one with a nullable `version` is deliberate. The
nullable form is shorter and reads as a puzzle a year later; this way "what is
live" and "what is being edited" are obvious from the table name alone. The
shared columns live in one abstract base so the pair cannot drift.

Cross-app foreign keys are lazy strings: `customers` imports `health` (for the
snapshot FK) and `health` needs `segments`, which imports `customers`. As
strings Django resolves them after every app is loaded and the cycle never
exists at import time.

**Both record types score** since delivery 2. Delivery 1 shipped Organizations
only (HRA-13) with `applies_to` already holding both choices, so Accounts
arrived without a schema change here. An Account default starts as a draft
(`provisioning.ensure_default_rubric`): until one is published nothing computes
an Account's score, which is what keeps HR-11 true for them.
"""

from django.conf import settings
from django.db import models

from . import catalogue


def signature_of(components):
    """A canonical, comparable form of one component set.

    Used to answer "has this been edited since it was published" without
    storing a diff. Weights are normalised first (`Decimal("4.0")` and
    `Decimal("4.00")` are the same weight, and the database may hand back
    either), and settings are sorted, so only a real change shows up.
    """
    return tuple(
        sorted(
            (
                component.key,
                component.weight.normalize(),
                component.when_missing,
                tuple(sorted((component.settings or {}).items())),
            )
            for component in components
        )
    )


class Rubric(models.Model):
    """One scorecard a tenant's admin maintains.

    A rubric with no `segment` is that tenant's default for its record type,
    and there is exactly one (the constraint below). A rubric *with* a segment
    is applied to every record in that segment, ahead of the default, highest
    `priority` first.

    `priority` is unique among a tenant's live segment rubrics of one type on
    purpose. HR-10 says ties break on an explicit integer and never on a name
    or an id; the only way to keep that promise is to make the integer a total
    order, so two rubrics cannot both claim the same rank. The alternative is a
    hidden fallback to `id`, which is exactly the thing nobody can explain in a
    QBR.
    """

    class AppliesTo(models.TextChoices):
        ORGANIZATION = catalogue.ORGANIZATION, "Organizations"
        ACCOUNT = catalogue.ACCOUNT, "Accounts"

    class Meta:
        ordering = ["applies_to", "-priority", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organisation", "applies_to"],
                condition=models.Q(segment__isnull=True, is_archived=False),
                name="one_default_rubric_per_org_and_type",
            ),
            models.UniqueConstraint(
                fields=["organisation", "applies_to", "priority"],
                condition=models.Q(segment__isnull=False, is_archived=False),
                name="segment_rubric_priority_is_a_total_order",
            ),
            models.CheckConstraint(
                condition=models.Q(band_good_min__gt=models.F("band_average_min")),
                name="rubric_bands_are_ordered",
            ),
        ]

    organisation = models.ForeignKey(
        "accounts.Organisation", related_name="health_rubrics", on_delete=models.CASCADE
    )
    name = models.CharField(max_length=120)
    applies_to = models.CharField(
        max_length=16, choices=AppliesTo.choices, default=AppliesTo.ORGANIZATION
    )
    #: Null for the tenant's default. Set for a segment rubric, which is
    #: resolved against the segment's membership across the whole tenant, not
    #: against the viewer's own book (see resolve.py and HRA-3).
    segment = models.ForeignKey(
        "segments.Segment",
        related_name="health_rubrics",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    priority = models.PositiveSmallIntegerField(default=0)
    #: Archived rather than deleted: a published version may still be the thing
    #: that scored a snapshot, and history has to stay readable (HR-12).
    is_archived = models.BooleanField(default=False)
    #: Where Good starts and where Average starts, on the fixed 0-10 scale
    #: (HR-6). Copied onto each version, because moving a cutoff changes what a
    #: score is called and that is a change worth versioning.
    band_good_min = models.DecimalField(max_digits=3, decimal_places=1, default=7.0)
    band_average_min = models.DecimalField(max_digits=3, decimal_places=1, default=4.0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="+",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.get_applies_to_display()})"

    @property
    def is_default(self):
        return self.segment_id is None

    @property
    def latest_version(self):
        return self.versions.first()

    @property
    def status(self):
        """`draft` until something has been published. A draft never resolves."""
        return "draft" if self.latest_version is None else "published"

    def has_unpublished_changes(self):
        """Whether the working definition differs from the published one.

        True for a draft: there is nothing published, so everything in it is
        unpublished. Compares the bands as well as the components, because a
        cutoff move changes what every score in the book is called.
        """
        version = self.latest_version
        if version is None:
            return True
        if (self.band_good_min, self.band_average_min) != (
            version.band_good_min,
            version.band_average_min,
        ):
            return True
        return signature_of(self.components.all()) != signature_of(version.components.all())


class _ComponentFields(models.Model):
    """What a component is, whether it is being edited or has been frozen.

    Abstract so the working row and the published copy cannot drift apart: a
    column added to one is a column added to both, which is the only way the
    publish step stays a plain copy.
    """

    class Meta:
        abstract = True
        ordering = ["position", "key"]

    #: A key from `catalogue.CATALOGUE`. Not a `choices` list: the catalogue
    #: belongs to code and gains entries without a migration, and a stored key
    #: whose entry has been retired must be readable rather than fatal.
    key = models.CharField(max_length=40)
    #: Any positive number. There is no required total: `score_from` rescales
    #: by the weight that was actually measurable, so weights are relative and
    #: the API reports each one's share instead (HR-4).
    weight = models.DecimalField(max_digits=5, decimal_places=2)
    when_missing = models.CharField(
        max_length=16,
        choices=[
            ("exclude", "Leave it out"),
            ("zero", "Count it as zero"),
            ("neutral", "Count it as neutral"),
        ],
        default="exclude",
    )
    #: Thresholds, validated against the entry's own schema
    #: (`CatalogueEntry.clean_settings`) before anything is stored.
    settings = models.JSONField(default=dict, blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"{self.key} ({self.weight})"


class RubricComponent(_ComponentFields):
    """One component of the working definition."""

    class Meta(_ComponentFields.Meta):
        abstract = False
        constraints = [
            models.UniqueConstraint(fields=["rubric", "key"], name="one_row_per_component_key"),
            models.CheckConstraint(
                condition=models.Q(weight__gt=0), name="component_weight_is_positive"
            ),
        ]

    rubric = models.ForeignKey(Rubric, related_name="components", on_delete=models.CASCADE)


class RubricVersion(models.Model):
    """A published definition, frozen. What a score points at.

    Never edited and never deleted while anything references it: the whole
    value of versioning is that a number from March can still be explained in
    October.
    """

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["rubric", "number"], name="one_row_per_version_number"),
        ]

    rubric = models.ForeignKey(Rubric, related_name="versions", on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    band_good_min = models.DecimalField(max_digits=3, decimal_places=1)
    band_average_min = models.DecimalField(max_digits=3, decimal_places=1)
    #: Why it changed, in the publisher's words. Worth more than the diff: the
    #: diff says what moved, this says what they were trying to fix.
    note = models.TextField(blank=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="+",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    published_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.rubric.name} v{self.number}"


class RubricVersionComponent(_ComponentFields):
    """One component as it was when its version was published."""

    class Meta(_ComponentFields.Meta):
        abstract = False
        constraints = [
            models.UniqueConstraint(
                fields=["version", "key"], name="one_frozen_row_per_component_key"
            ),
            models.CheckConstraint(
                condition=models.Q(weight__gt=0), name="frozen_component_weight_is_positive"
            ),
        ]

    version = models.ForeignKey(RubricVersion, related_name="components", on_delete=models.CASCADE)
    #: The catalogue's label for `key` at the moment this was published.
    #:
    #: Stored rather than looked up live, which is the one place this table
    #: holds something the working row does not. A published version is the
    #: explanation a historical score has, and an entry retired from the
    #: catalogue would otherwise degrade a year of history to a raw key like
    #: `customer_touch`. Renaming a label in the catalogue does not rewrite
    #: what an old version said either, which is the same promise the weights
    #: and thresholds already make.
    #:
    #: Blank for a row frozen before this column existed; readers fall back to
    #: the live catalogue and then to the key.
    label = models.CharField(max_length=120, blank=True, default="")


# --- Live health (spec 2026-11-22, delivery 1) --------------------------------
#
# Three tables behind "a drop is seen within minutes, not the next morning":
# `Signal` (what happened, no text), `DirtyRecord` (who needs re-scoring) and
# `DailyHealth` (what health read today, the baseline a drop is measured
# against). All three hang off exactly one of an Organization (`customer`) or
# an Account, the same shape as `customers.HealthSnapshot`, for the same
# reasons; the shared columns and constraints live in `_OnOneRecord`.


def _one_record(prefix):
    """The constraints every per-record table here repeats: exactly one parent,
    and (per `unique_with`) one row per parent."""
    return [
        models.CheckConstraint(
            condition=(
                models.Q(customer__isnull=False, account__isnull=True)
                | models.Q(customer__isnull=True, account__isnull=False)
            ),
            name=f"{prefix}_belongs_to_exactly_one_record",
        ),
    ]


class Signal(models.Model):
    """One interaction that can move a record's health, from any source.

    Every connector (mail, Slack, a ticket system, the inbound webhook, a
    person logging a call) already files its own record: a `customers.Email`,
    `Ticket`, `Call`, `Activity` or `SlackConversation`. This is the one shape
    all of them are read through once filed, so a new connector only has to
    file its record and nothing downstream changes (spec LH-1).

    **No text.** Who, when, what kind, how it sounded and how severe; never a
    subject, body or name. The filed record keeps the words.

    One row per filed record (`record_model`, `record_id`), written by
    `services.health.live` from the records' own saves, so a re-sync or a
    duplicate webhook that updates the same record updates the same row.
    The exception (delivery 4) is a signal posted straight to an inbound
    webhook, which is its own record: see `external_id`.
    """

    class Sentiment(models.IntegerChoices):
        NEGATIVE = -1, "Negative"
        NEUTRAL = 0, "Neutral"
        POSITIVE = 1, "Positive"

    organisation = models.ForeignKey(
        "accounts.Organisation", related_name="health_signals", on_delete=models.CASCADE
    )
    customer = models.ForeignKey(
        "customers.Customer",
        related_name="health_signals",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    account = models.ForeignKey(
        "customers.Account",
        related_name="health_signals",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    #: Where it came from: "gmail", "outlook", "imap", "slack", "jira",
    #: "zendesk", "freshdesk", "webhook", or "manual" for a person's own entry.
    source = models.CharField(max_length=24)
    #: What it is: "email", "ticket", "call", "activity", "message".
    kind = models.CharField(max_length=16)
    record_model = models.CharField(max_length=32, help_text="The filed record's model name.")
    record_id = models.PositiveBigIntegerField(help_text="The filed record's id.")
    occurred_at = models.DateTimeField()
    sentiment = models.SmallIntegerField(
        choices=Sentiment.choices,
        null=True,
        blank=True,
        help_text="Null until the record is classified, and for a source that "
        "is not the customer's voice (a colleague's Slack thread, SE1-2).",
    )
    severity = models.CharField(
        max_length=16, blank=True, default="", help_text="A ticket's priority; blank otherwise."
    )
    #: A small closed set (`live.RISK_FLAGS`), e.g. ["p1_ticket", "negative"].
    risk_flags = models.JSONField(default=list, blank=True)
    #: Delivery 4: a signal a company's own system posted to its inbound
    #: webhook has no filed record behind it. It is `record_model` "inbound",
    #: `record_id` the connector's id, and the sender's own id here; blank on
    #: every signal made from a filed record.
    external_id = models.CharField(max_length=128, blank=True, default="")
    connector = models.ForeignKey(
        "connectors.Connector",
        related_name="health_signals",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        help_text="The inbound webhook it arrived on; null for a filed record's signal.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            *_one_record("healthsignal"),
            # Plain, so `ON CONFLICT` can name it: one per filed record
            # (external_id ""), one per sender id on an inbound webhook.
            models.UniqueConstraint(
                fields=["record_model", "record_id", "external_id"],
                name="healthsignal_one_per_source_record",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "occurred_at"]),
            models.Index(fields=["account", "occurred_at"]),
            models.Index(fields=["organisation", "occurred_at"]),
        ]

    def __str__(self):
        return f"{self.kind}:{self.record_id} ({self.source})"


class DirtyRecord(models.Model):
    """A record something has happened to since it was last scored.

    Written (upserted) whenever a `Signal` is; the `health` tick re-scores
    every dirty record and clears the rows it read (spec LH-4). `marked_at`
    moves forward on every new mark, so a record marked again while the tick
    is scoring it stays dirty for the next pass instead of being lost.
    """

    customer = models.OneToOneField(
        "customers.Customer",
        related_name="+",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    account = models.OneToOneField(
        "customers.Account",
        related_name="+",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    marked_at = models.DateTimeField()

    class Meta:
        constraints = _one_record("dirtyrecord")

    def __str__(self):
        return (
            f"{'customer' if self.customer_id else 'account'}:{self.customer_id or self.account_id}"
        )


class DailyHealth(models.Model):
    """What one record's health and pulse read on one day.

    The day's latest reading: the `health` tick upserts today's row each time it
    re-scores a record, and the nightly job writes it for every record. A drop
    is measured against these rows (spec LH-6, delivery 2), and the churn
    features move onto them in delivery 5.

    Beside `customers.HealthSnapshot`, not instead of it: that table stays the
    monthly record the Movement chart, the stories and the warehouse read,
    each built around one row a month. Kept for the life of the workspace.
    """

    customer = models.ForeignKey(
        "customers.Customer",
        related_name="daily_health",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    account = models.ForeignKey(
        "customers.Account",
        related_name="daily_health",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    day = models.DateField()
    health_score = models.DecimalField(max_digits=3, decimal_places=1)
    pulse_value = models.DecimalField(
        max_digits=2,
        decimal_places=1,
        null=True,
        blank=True,
        help_text="The computed account pulse, 1.0-5.0, or null when nothing measured it.",
    )
    #: The two pulses as they stood, so the churn model can read a day the way
    #: it reads a month-end `HealthSnapshot` (delivery 5). Null before then.
    csm_pulse_score = models.PositiveSmallIntegerField(null=True, blank=True)
    ai_pulse_value = models.PositiveSmallIntegerField(null=True, blank=True)
    rubric_version = models.ForeignKey(
        RubricVersion,
        related_name="daily_health",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="The published scorecard that produced health_score; null on the "
        "shipped defaults, as on HealthSnapshot.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["day", "id"]
        constraints = [
            *_one_record("dailyhealth"),
            # Plain, not partial, uniques: Postgres never treats two NULLs as
            # equal, so an Account row cannot collide with another on the
            # null `customer`, and a plain constraint is one `ON CONFLICT`
            # can name, which lets the nightly job upsert a book in one
            # statement.
            models.UniqueConstraint(
                fields=["customer", "day"], name="dailyhealth_one_per_customer_per_day"
            ),
            models.UniqueConstraint(
                fields=["account", "day"], name="dailyhealth_one_per_account_per_day"
            ),
        ]

    def __str__(self):
        return f"{self.customer_id or self.account_id} @ {self.day}: {self.health_score}"


class DailyRollup(models.Model):
    """What one record's signals added up to on one day, from one source,
    of one kind (spec LH-10, delivery 5).

    `Signal` rows are kept 13 months; these are kept for the life of the
    workspace. They are what modules score from, what trend lines read, and
    what the warehouse gets (LH-11), so nothing downstream needs a raw signal
    older than the last few days. Rebuilt from the record's signals whenever
    one is written (`services.health.rollups`); a day older than the signals'
    retention is never rebuilt, because its signals are gone and this row is
    the only record of it.

    Still no text: counts, a sentiment sum and how many signals carried each
    risk flag.
    """

    customer = models.ForeignKey(
        "customers.Customer",
        related_name="health_rollups",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    account = models.ForeignKey(
        "customers.Account",
        related_name="health_rollups",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    day = models.DateField()
    source = models.CharField(max_length=24)
    kind = models.CharField(max_length=16)
    count = models.PositiveIntegerField()
    #: Over the classified signals only: `sentiment_sum / sentiment_count` is
    #: the day's average, and both add across days.
    sentiment_sum = models.IntegerField(default=0)
    sentiment_count = models.PositiveIntegerField(default=0)
    #: `{flag: how many signals carried it}`, for `live.RISK_FLAGS`.
    flags = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["day", "id"]
        constraints = [
            *_one_record("dailyrollup"),
            models.UniqueConstraint(
                fields=["customer", "day", "source", "kind"],
                name="dailyrollup_one_per_customer_day_source_kind",
            ),
            models.UniqueConstraint(
                fields=["account", "day", "source", "kind"],
                name="dailyrollup_one_per_account_day_source_kind",
            ),
        ]

    def __str__(self):
        return f"{self.customer_id or self.account_id} @ {self.day}: {self.count} {self.kind}"


class Milestone(models.Model):
    """Something the nightly job does once per deployment and must remember
    having done: `signals_backfilled`, the pass that gives every filed
    record of any age its signal so its day reaches the rollups
    (`rollups.backfill_once`)."""

    name = models.CharField(max_length=64, unique=True)
    reached_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name
