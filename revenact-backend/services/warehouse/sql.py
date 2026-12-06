"""The warehouse's SQL, in one place so it can be read as a whole.

`{ds}` is the dataset, filled from settings (never from a request); every
tenant value is a named query parameter.

**What the churn model sees.** One row per organization per reading,
describing it *as of that date*: its health and pulses then, how health
moved over the three months before, and how much contact it had in the 90
days before. A reading is a month-end snapshot for the history from before
daily readings existed, and one daily reading a week since (live health
spec LH-9; validated against the month-end form on the same data: the same
rows, labels and counts, and a three-month change measured by date rather
than by counting three snapshots back). Nothing that is only known today (current NPS, ARR,
renewal date) goes in — a churned customer's current values are its
post-churn values, and a model trained on those learns the answer, not the
signal.

The label: did it churn within the 90 days after that month. A row is
labelled only once those 90 days have passed (or it already churned), so the
model never learns "no churn" from a month whose outcome isn't in yet.
"""

#: Feature columns, in the order the model takes them, with how they read
#: on screen. The API returns these labels, never the column names.
FEATURES = {
    "health_score": "Health score",
    "csm_pulse_score": "CSM pulse",
    "ai_pulse_value": "AI pulse",
    "health_change_3m": "Health change over 3 months",
    "tickets_90d": "Tickets in the last 90 days",
    "emails_90d": "Emails in the last 90 days",
    "calls_90d": "Calls in the last 90 days",
    "activities_90d": "Activities in the last 90 days",
    "days_since_contact": "Days since last contact",
}

HORIZON_DAYS = 90
#: "About three months earlier" for the health change: a little under 90, so
#: a month-end still finds the month-end three before it.
CHANGE_DAYS = 85

CHURN_FEATURES_VIEW = """
CREATE OR REPLACE VIEW `{ds}.churn_features` AS
WITH readings AS (
  -- Month-end snapshots: the history from before daily readings existed.
  SELECT s.organisation_id, s.customer_id, s.captured_on AS as_of,
         s.health_score, s.csm_pulse_score, s.ai_pulse_value
  FROM `{ds}.health_snapshots` s
  WHERE s.captured_on < (
    SELECT IFNULL(MIN(day), DATE '9999-12-31') FROM `{ds}.daily_health`
  )
  UNION ALL
  -- Then one reading a week (Mondays): consecutive days are too alike to
  -- each count as evidence. And each record's newest, which is the row a
  -- prediction is made from.
  SELECT d.organisation_id, d.customer_id, d.day AS as_of,
         d.health_score, d.csm_pulse_score, d.ai_pulse_value
  FROM `{ds}.daily_health` d
  QUALIFY EXTRACT(DAYOFWEEK FROM d.day) = 2
    OR d.day = MAX(d.day) OVER (PARTITION BY d.customer_id)
),
changes AS (
  -- Against the newest reading about three months earlier ({change} days or
  -- more). By date, not by counting rows back: readings are not evenly spaced.
  SELECT n.customer_id, n.as_of, n.health_score - p.health_score AS health_change_3m
  FROM readings n
  JOIN readings p
    ON p.customer_id = n.customer_id
    AND p.as_of <= DATE_SUB(n.as_of, INTERVAL {change} DAY)
  QUALIFY ROW_NUMBER() OVER (PARTITION BY n.customer_id, n.as_of ORDER BY p.as_of DESC) = 1
),
touches AS (
  SELECT
    n.customer_id,
    n.as_of,
    IFNULL(SUM(IF(r.kind = 'ticket', r.count, 0)), 0) AS tickets_90d,
    IFNULL(SUM(IF(r.kind = 'email', r.count, 0)), 0) AS emails_90d,
    IFNULL(SUM(IF(r.kind = 'call', r.count, 0)), 0) AS calls_90d,
    IFNULL(SUM(IF(r.kind = 'activity', r.count, 0)), 0) AS activities_90d,
    DATE_DIFF(n.as_of, MAX(r.day), DAY) AS days_since_contact
  FROM readings n
  LEFT JOIN `{ds}.daily_rollups` r
    ON r.customer_id = n.customer_id
    AND r.organisation_id = n.organisation_id
    AND r.day <= n.as_of
    AND r.day > DATE_SUB(n.as_of, INTERVAL {horizon} DAY)
  GROUP BY n.customer_id, n.as_of
)
SELECT
  n.organisation_id,
  n.customer_id,
  n.as_of,
  n.health_score,
  n.csm_pulse_score,
  n.ai_pulse_value,
  g.health_change_3m,
  t.tickets_90d,
  t.emails_90d,
  t.calls_90d,
  t.activities_90d,
  t.days_since_contact,
  c.churn_date IS NOT NULL
    AND c.churn_date > n.as_of
    AND c.churn_date <= DATE_ADD(n.as_of, INTERVAL {horizon} DAY) AS churned,
  -- The outcome is known: the window has closed, or it churned inside it.
  (DATE_ADD(n.as_of, INTERVAL {horizon} DAY) <= CURRENT_DATE()
    OR (c.churn_date > n.as_of AND c.churn_date <= CURRENT_DATE())) AS labelled,
  -- Still a customer on that date.
  (c.churn_date IS NULL OR c.churn_date > n.as_of) AS active_then
FROM readings n
JOIN touches t USING (customer_id, as_of)
LEFT JOIN changes g USING (customer_id, as_of)
JOIN `{ds}.customers` c ON c.id = n.customer_id AND c.organisation_id = n.organisation_id
"""

#: How many labelled rows of each class an organisation needs before its
#: model is trained at all. Below this a "probability" is noise with a
#: decimal point, and the screen shows the rule-based estimate alone.
MIN_CHURNED_ROWS = 10
MIN_RETAINED_ROWS = 10

TRAINING_COUNTS = """
SELECT
  COUNTIF(churned) AS churned_rows,
  COUNTIF(NOT churned) AS retained_rows
FROM `{ds}.churn_features`
WHERE organisation_id = @org AND labelled AND active_then
"""

# One model per tenant, trained only on that tenant's own history: no
# organisation's customers ever shape another's predictions.
TRAIN = """
CREATE OR REPLACE MODEL `{ds}.churn_org_{org}`
OPTIONS (
  model_type = 'LOGISTIC_REG',
  input_label_cols = ['churned'],
  auto_class_weights = TRUE,
  data_split_method = 'RANDOM',
  data_split_eval_fraction = 0.2,
  enable_global_explain = TRUE
) AS
SELECT {features}, churned
FROM `{ds}.churn_features`
WHERE organisation_id = @org AND labelled AND active_then
"""

EVALUATE = "SELECT roc_auc FROM ML.EVALUATE(MODEL `{ds}.churn_org_{org}`)"

# Today's live organizations, each at its latest snapshot.
_CURRENT = """
SELECT f.*
FROM `{ds}.churn_features` f
JOIN `{ds}.customers` c ON c.id = f.customer_id AND c.organisation_id = f.organisation_id
WHERE f.organisation_id = @org
  AND c.churn_date IS NULL
  AND c.lifecycle_stage != 'churn'
  AND NOT c.is_archived
QUALIFY ROW_NUMBER() OVER (PARTITION BY f.customer_id ORDER BY f.as_of DESC) = 1
"""

PREDICT = (
    """
WITH current_rows AS ("""
    + _CURRENT
    + """),
predicted AS (
  SELECT
    customer_id,
    as_of,
    (SELECT p.prob FROM UNNEST(predicted_churned_probs) p WHERE p.label) AS probability
  FROM ML.PREDICT(MODEL `{ds}.churn_org_{org}`, (SELECT * FROM current_rows))
),
explained AS (
  SELECT customer_id, TO_JSON_STRING(top_feature_attributions) AS drivers
  FROM ML.EXPLAIN_PREDICT(
    MODEL `{ds}.churn_org_{org}`,
    (SELECT * FROM current_rows),
    STRUCT(3 AS top_k_features)
  )
)
SELECT customer_id, as_of, probability, drivers
FROM predicted JOIN explained USING (customer_id)
"""
)

#: AI cost and quality, for Looker Studio or the console. A view, so it is
#: always current with the last export and costs nothing until read.
AI_USAGE_DAILY_VIEW = """
CREATE OR REPLACE VIEW `{ds}.ai_usage_daily` AS
SELECT
  organisation_id,
  DATE(created_at) AS day,
  purpose,
  provider,
  model,
  COUNT(*) AS calls,
  COUNTIF(outcome = 'failed') AS failed,
  COUNTIF(outcome = 'over_budget') AS over_budget,
  COUNTIF(fallback_used) AS fallbacks,
  COUNTIF(no_answer) AS no_answer,
  SUM(input_tokens) AS input_tokens,
  SUM(output_tokens) AS output_tokens,
  APPROX_QUANTILES(latency_ms, 100)[OFFSET(50)] AS latency_p50_ms,
  APPROX_QUANTILES(latency_ms, 100)[OFFSET(95)] AS latency_p95_ms
FROM `{ds}.model_calls`
GROUP BY organisation_id, day, purpose, provider, model
"""


# --- The date-partitioned tables (LH-11) -------------------------------------


def create_daily(dataset, table, schema):
    """DDL for a table partitioned by its `day`. Run before every export, so
    the delete below has a table to delete from on the first night."""
    columns = ", ".join(f"{name} {kind}" for name, kind in schema)
    return f"CREATE TABLE IF NOT EXISTS `{dataset}.{table}` ({columns}) PARTITION BY day"


def delete_since(dataset, table):
    """Clear the days about to be exported again. `@since` is an ISO date."""
    return f"DELETE FROM `{dataset}.{table}` WHERE day >= DATE(@since)"


def delete_all(dataset, table):
    return f"DELETE FROM `{dataset}.{table}` WHERE TRUE"


def delete_orphans(dataset, table):
    """Rows of a record that is no longer in `customers`: deleted here means
    gone there (docs/data-classification.md)."""
    return (
        f"DELETE FROM `{dataset}.{table}` "
        f"WHERE customer_id NOT IN (SELECT id FROM `{dataset}.customers`)"
    )


def render(statement, dataset, org=None):
    return statement.format(
        ds=dataset,
        org=org,
        horizon=HORIZON_DAYS,
        change=CHANGE_DAYS,
        features=", ".join(FEATURES),
    )
