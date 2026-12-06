# Live health signals: a drop caught within minutes (2026-11-22)

Owner request (2026-11-22): connectors (Slack, Jira, email today; many more later) feed health and churn
risk. A sudden drop should reach the account owner **within minutes**, as a To-Do item they are told
about in Slack. Organizations and Accounts that might churn are listed, refreshed nightly. We must not
keep every datapoint forever, and must not re-send everything to BigQuery every night.

Builds on the health rubric (HR-n), the monthly `HealthSnapshot`, the nightly `run_health_maintenance`,
the Scheduler ticks (`core/ticks.py`), Recommended work (`services/work/recommend.py`) and the BigQuery
warehouse (`services/warehouse`, #198).

## 1. Where we are today

| Piece | Today | Problem for this request |
|---|---|---|
| Health score | recomputed nightly, overwrites `Customer.health_score` | a drop at 10:00 is seen at 01:30 next day |
| Sentiment of an email / ticket / Slack thread | `classify_interactions`, nightly | the fastest drop signal is a day late |
| History | `HealthSnapshot`, one row per record per **month-end** | ~12 points a year: no baseline for "sudden", thin churn training |
| Pulse history | last 10 daily dots in a JSON field | not queryable as a series |
| Gmail | push (Pub/Sub) | fine |
| Slack | push (Events API) | fine |
| Outlook | polled on the `mail` tick (every minute) | fine for minutes; Graph change notifications later |
| Jira, Zendesk, Freshdesk | polled on the `tickets` tick (every 10 min) | up to 10 min late, and all three offer webhooks |
| Any other system | inbound webhook (`/connectors/<id>/inbound/`), tickets only | only knows tickets |
| BigQuery | four tables replaced in full nightly; `export_all` holds each in memory | grows with all history, every night |

A time-series database (Timescale, Influx) is **not** part of this design. Health moves at most a few times
a day per record; the volume is records × days, which Postgres holds comfortably, and Cloud SQL does not
offer the TimescaleDB extension. Revisit only for raw product telemetry (LH-12).

## 2. What the owner sees

Acme's champion emails "we're reviewing alternatives before renewal". Within a few minutes:

> **Slack DM to Priya (Acme's owner):** Acme Corp needs attention — cancellation language in an email from
> their champion; health fell from Good (7.8) to Average (5.9) today. *Open in To-Do*

The To-Do item names the trigger, links the email (for those who may read it), shows the score then and
now, and offers the usual actions. The same record is not raised twice for the same reason the same day.

Nightly, the **At risk** list ranks Organizations and Accounts by churn probability (the tenant's model
when trained, the rule-based estimate otherwise), with its top drivers.

## 3. Decisions (LH-n)

### Ingest

- **LH-1, one signal shape for every connector.** A new `health.Signal` row per interaction that can move
  health: organisation, exactly one of customer/account, `source` (gmail, outlook, slack, jira, zendesk,
  freshdesk, webhook, ...), `kind` (email, message, ticket, call, activity, usage, ...), `occurred_at`,
  `sentiment` (-1..1 or null), `severity` (null, or the ticket priority), `risk_flags` (a small set:
  `cancellation_intent`, `escalation`, `champion_left`, `p1_ticket`, `negative_turn`), `external_id`,
  and the filed record it came from (model and id). **No text.** Unique on the filed record, and the
  syncs already de-duplicate filed records by the source's external id, so a re-sync or a duplicate
  webhook never counts twice. The filed records (`customers.Email`, `Ticket`,
  `SlackConversation`, ...) keep the text, as today; scoring reads only signals. A new connector maps its
  data into this one shape and nothing downstream changes.
- **LH-2, classify on arrival, not nightly.** (Already true for mail, ticket syncs and calls: they call
  `classify_records` on the rows they file. Slack threads are not classified, by SE1-2.) When a record is
  filed (push or poll), it is classified in the same pass, in small batches, and its signal written with sentiment and risk flags. The nightly
  `classify_interactions` stays as the sweep for anything that failed or ran over budget. Classification
  stays on the cheapest model that passes the existing evals; the per-tenant budget still applies, and an
  over-budget record waits for the nightly sweep rather than blocking ingest.
- **LH-3, webhooks wherever the source has them; polling stays as the safety net.** Push for Gmail
  (have), Slack (have), Jira (webhooks), Zendesk (webhooks/triggers), Freshdesk (webhooks), Outlook
  (Graph change notifications), and the generic inbound webhook widened from tickets to any signal. Each
  push endpoint verifies its sender (signature or OIDC) before reading the body, as Gmail and Slack do.
  The existing poll ticks keep running at a slower cadence to catch what a webhook missed; LH-1's
  uniqueness makes the overlap harmless.

### Recompute and alert

- **LH-4, recompute only what changed.** Writing a signal marks its record dirty
  (`health.DirtyRecord`, one row per record, upserted). A new `health` tick every 2 minutes
  (Cloud Scheduler, advisory-locked like the others) recomputes health and pulse for dirty records only,
  then clears them. The nightly job still recomputes everything, because time alone moves health
  (days since contact).
- **LH-5, a daily reading beside the monthly snapshot.** A new `health.DailyHealth` holds one row per
  record per day (health score, computed pulse, scorecard version): the tick upserts **today's** row for
  each record it re-scores, and the nightly job writes today's row for every record. `HealthSnapshot`
  stays monthly and untouched: the Movement chart, the stories, attention rules, Work, the agents and the
  warehouse each read it as one row a month, and changing its grain would mean changing every one of
  them for no gain. (Revised in D1; the first draft made the snapshot itself daily.)
- **LH-6, three triggers, all firing a drop.**
  1. **Risk event:** a signal in the last 7 days carrying `cancellation_intent`, `champion_left`
     (both read by the classifier, stored as `ai_risk` on the filed record), `escalation` or
     `p1_ticket`. A negative tone alone does not page: it moves the score, and the score pages for it.
  2. **Category change down:** Good → Average/Poor, or Average → Poor, against the record's own
     14-day median. (Revised in D2; the first draft compared with yesterday, which a record hovering
     on a cutoff would trip daily and which stood for one day only.)
  3. **Score fall:** today's score below the record's own 14-day median by at least the tenant's
     threshold (default 1.5 points on the 0–10 scale), so a naturally volatile record does not page.

  2 and 3 need three earlier daily readings. Each reason stands while it is true; the item expires
  once none holds.
- **LH-7, a drop becomes a To-Do item, announced in the app and in Slack.** It goes through
  Recommended work as the existing kind `health_drop` (its nightly month-end rule is replaced), routed
  by the existing rules. Told at once and by name, outside the one-notice-a-day rule: to the person
  whose queue it is in and to the record's owner when that is someone else. Always in the app; by
  Slack DM from the connection's bot too when the connection holds `chat:write` and the person linked
  their Slack account. (Revised in D2; the first draft made Slack and in-app alternatives.) One open
  `health_drop` item per record: a second reason updates it (adds the reason) instead of a second item
  or a second ping. A new risk event after a dismissal comes back inside the cooldown.
- **LH-8, silence is caught when it starts.** "No contact in N days" (default 30, a tenant setting)
  produces no event, so the nightly job checks it and raises the same item with the reason "gone
  quiet", for the 7 days after the record crosses N. Not every day after: a book of long-quiet records
  would otherwise all page on the first night.

### Churn risk

- **LH-9, at-risk stays nightly.** The churn model trains and scores nightly as today, on **daily**
  features instead of month-end ones (many more rows per customer, so tenants reach the training
  minimum sooner). The rule-based estimate (`services/customers/churn.py`) remains the fallback until a
  tenant's model can train. An At risk list on Organizations and Accounts reads `ChurnPrediction` (or
  the estimate), ranked, with drivers.

### Modular health

Owner request (2026-11-28): every company connects different connectors and measures health differently,
so health must be made of modules a company can customise. The scorecard machinery already does the
customising (weights, thresholds, segments, versions, preview: HR-n); what is fixed is the catalogue.

- **LH-13, a connector brings its own modules.** Each connector declares the metrics it can supply as
  catalogue entries defined over signals (LH-1), for example Jira: open P1 tickets, ticket volume,
  negative ticket sentiment. A tenant's catalogue is the shipped entries plus the modules of the
  connectors it has connected; a module whose connector is not connected stays visible and unusable
  (`available=False`, as CES is today), and one whose connector is later disconnected scores as
  unmeasurable (the component's `when_missing` decides, HR-5) rather than as zero.
- **LH-14, a company can define its own module, from fixed choices.** A custom module is data, not
  code: a source (or any), a kind, a measure (count, count carrying one risk flag, average sentiment,
  days since the last one), a window in days, and the two values where the ratio reads 0 and 1. Still
  not a formula language (HR-3): every choice is from a closed list or a bounded number, so any score
  can be explained in a sentence. Written only with `manage_health_rubric`, tenant-scoped, and frozen
  into the `RubricVersion` on publish with its definition, so editing or deleting a module never
  changes what a stored score meant (HR-7). (As built in D3: no table of its own. A module is a
  scorecard component with key `signal:<slug>` whose definition is its `settings`, which is what makes
  the freeze and everything in LH-15 free. A connector module is a ready-made definition.)
- **LH-15, modules plug into the scorecard unchanged.** Connector and custom modules are components
  like the shipped ten: weight, `when_missing`, segment scorecards, preview and publish all apply, and
  the `health` tick (LH-4) re-scores them with everything else. They read `health.Signal` directly at
  first, over a 90-day horizon (revised in D3 from the signals' full 13 months, to keep a scoring pass
  to one bounded query), and move onto `DailyRollup` when it exists (LH-10), which lifts the horizon.
  A module naming one source is unmeasurable for a record with no signal from it in the horizon.

### Storage and retention

- **LH-10, what we keep and for how long.**

  | Data | Kept | Why |
  |---|---|---|
  | Filed content with text (emails, tickets, Slack threads, call notes) | while the record is a customer, then **24 months**; tenant-configurable down to 12 | people read it in Communications; closes DATA-04's open gap |
  | `health.Signal` (no text) | **13 months** | the 90-day features plus a year for seasonality |
  | `health.DailyRollup` (per record, per day, per source: counts, avg sentiment, risk flags, days since contact) | for the life of the workspace | small; what the model and trend charts read long-term |
  | `HealthSnapshot` (daily) | for the life of the workspace | the only record of what health *was* |
  | Raw webhook payloads | not stored | filed and dropped, as Slack events are today |

  At 10,000 customers, daily snapshots are ~3.6M rows a year and rollups a few times that: narrow rows
  Postgres handles; partition by month once a table passes ~50M rows. Pruning runs in the nightly job
  and is audited with counts only.

### Warehouse

- **LH-11, BigQuery gets rollups incrementally, not everything nightly.** The `interactions` table is
  replaced by `daily_rollups` and `health_snapshots` by its daily form, both **date-partitioned and
  appended** with only the days since the last successful export (a watermark per table), plus today's
  rows re-written. `model_calls` is appended the same way. `customers` stays a full replace (small).
  The export streams rows in pages instead of holding a table in memory. Deletions: deleting a
  workspace or record queues a `DELETE ... WHERE` in BigQuery in the same nightly run, so the
  "deleted here, gone there" promise in data-classification still holds.
- **LH-12, product telemetry later, through Pub/Sub straight to BigQuery.** When customers' own product
  usage arrives (logins, feature events: potentially millions a day), raw events go through Pub/Sub into
  BigQuery directly, never Postgres. A daily BigQuery query writes per-record usage rollups back as
  signals of kind `usage`. That is the point at which a time-series workload exists; not before.

## 4. Out of scope

- Real-time charts on the dashboard (they stay daily).
- Intraday churn scoring (LH-9: nightly).
- Building the product-telemetry pipeline (LH-12 records the direction only).

## 5. Open questions for the owner

1. Default score-fall threshold (LH-6.3): 1.5 points against the 14-day median. Should tenants be able to
   change it in the health settings from day one?
2. Retention default for filed content (LH-10): 24 months after churn. Do any contracts require shorter?

## 6. Deliveries

- **D1, signals and live recompute.** `health.Signal` (written from every interaction model's own save,
  so every ingest path is covered), `DirtyRecord`, the `health` tick (every 2 minutes), `DailyHealth`
  written by the tick and the nightly job.
- **D2, drop alerts.** LH-6 triggers, the `health_drop` recommendation source, Slack DM, de-duplication,
  nightly silence check.
- **D3, modular health.** Connector modules (LH-13), the custom module builder (LH-14), both scored
  through the existing scorecards (LH-15), and the editor for them in Health scoring. Moved ahead of
  webhooks by the owner (2026-11-28).
- **D4, webhooks.** Jira, Zendesk, Freshdesk webhooks; generic inbound webhook for any signal; the
  poll slowed to a safety net for a source that is pushing. As built: a push is a wake-up that runs
  the connector's ordinary sync, never data, so no vendor payload is parsed or trusted; the admin
  pastes a URL and a secret into the source (registering it through each vendor's API is left for
  later, since it cannot be verified without live vendor accounts); and Outlook stays on its
  one-minute poll, where Graph change notifications would save under a minute for a subscription
  lifecycle to maintain.
- **D5, rollups, retention, warehouse.** `DailyRollup`, pruning (LH-10), incremental partitioned export
  (LH-11), churn features on daily rows, At risk list; modules move onto rollups (LH-15). As built:
  - A rollup is rebuilt whenever its record's signals are written, and nightly as a sweep. A day older
    than the signals' retention is written once and never rebuilt. The first nightly run gives every
    filed record of any age its signal, so history from before delivery 1 is in the rollups.
  - Modules read rollups over 365 days (was 90 on raw signals).
  - Signals are pruned at 13 months. **Filed content of churned customers is only counted nightly**;
    deleting it takes `prune_churned_content --apply`, run by a person, because it is irreversible.
    The retention period is 24 months; a per-tenant setting is not built.
  - The warehouse gets `daily_health` and `daily_rollups`, date-partitioned and incremental (the last
    2 and 35 days re-sent nightly, everything on the 1st of a month), in pages; `model_calls` is
    append-only; `customers` and the monthly snapshots stay full replaces. `interactions` is no
    longer exported.
  - The churn model reads month-end snapshots for the history before daily readings exist and one
    daily reading a week after, with its touch counts from the rollups. Validated in a scratch
    dataset against the previous view on the same data: identical rows, labels and counts; the
    three-month change is now measured by date, where the old SQL counted three snapshots back
    whatever their spacing.

Each delivery ships with unit, integration and end-to-end tests, `docs/API_CONTRACTS.md` and
`docs/data-classification.md` updates, and audit events with ids and counts only.
