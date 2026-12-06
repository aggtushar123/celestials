import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { Customer, HealthComponent } from '../../../features/customers/customersSlice';
import { scoredByLabel } from '../../../features/health/rubricText';
import { Card, FOCUS, LoadingState, NUM } from '../../ui';
import { BREAKDOWN_ROW, band } from './breakdownBands';

function Row({ component }: { component: HealthComponent }) {
  if (!component.available || component.ratio == null) {
    return (
      <li className={`${BREAKDOWN_ROW} text-ink-muted`}>
        <span className="truncate">{component.label}</span>
        <span aria-hidden="true" className="h-1.5 rounded-full bg-line" />
        <span>No data</span>
      </li>
    );
  }
  const tone = band(component.ratio);
  return (
    <li className={BREAKDOWN_ROW}>
      <span className="truncate text-ink">{component.label}</span>
      <span aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-line">
        <span className={`block h-full ${tone.bar}`} style={{ width: `${component.ratio * 100}%` }} />
      </span>
      <span className="text-ink-muted">
        <span className={`${NUM} text-ink`}>
          {component.points}/{component.weight}
        </span>{' '}
        · {tone.word}
      </span>
    </li>
  );
}

/** The panel the Health tile opens, on either detail page: its failure, a
 *  skeleton while the record reads, or what it breaks health into. */
export function BreakdownPanel({
  id,
  label,
  error,
  children,
}: {
  id: string;
  /** "Health breakdown", "Account pulse": the region's name. */
  label: string;
  error: string | null;
  /** What it shows; null while the record reads. */
  children: ReactNode | null;
}) {
  return (
    <Card as="section" id={id} aria-label={label}>
      {error ? (
        <p role="alert" className="text-[13px] text-danger-ink">
          {error}
        </p>
      ) : children === null ? (
        <LoadingState label={`Loading the ${label.toLowerCase()}`} variant="block" />
      ) : (
        children
      )}
    </Card>
  );
}

/** What the health score is made of: the scorecard's components from
 *  `/customers/{id}/`'s `health_breakdown`, each as points of its weight.
 *
 *  `canEditRubric` decides whether the scorecard line is a link (FD-8). A
 *  prop rather than a `useCapability` call inside, deliberately: this is a
 *  presentational component rendered from more than one place, and reaching
 *  into the store from it would make every caller need a Provider to render
 *  a panel of text. It defaults to the safe answer — plain text — so a caller
 *  that has not thought about it never shows a link to a page that would
 *  refuse the reader. */
export function HealthBreakdown({
  id,
  customer,
  error,
  canEditRubric = false,
  children,
}: {
  id: string;
  customer: Customer | null;
  error: string | null;
  canEditRubric?: boolean;
  /** Shown under the components once the record has read (the churn model). */
  children?: ReactNode;
}) {
  return (
    <BreakdownPanel id={id} label="Health breakdown" error={error}>
      {customer ? (
        <>
          <HealthComponents record={customer} rubricBase="/settings/health/organizations" canEditRubric={canEditRubric} />
          {children}
        </>
      ) : null}
    </BreakdownPanel>
  );
}

/** What any scored record carries about its score: an Organization always,
 *  an Account from its detail endpoint. */
export interface ScoredRecord {
  health_breakdown?: HealthComponent[];
  health_score_is_overridden?: boolean;
  health_rubric?: { id: number; name: string; version: number } | null;
}

/** The components list, its footnote and the "Scored by" line. Shared by the
 *  Organization and Account panels; `rubricBase` is the Settings tab the
 *  scorecard lives under, so the link opens the right one. */
export function HealthComponents({
  record,
  rubricBase,
  canEditRubric,
}: {
  record: ScoredRecord;
  rubricBase: string;
  canEditRubric: boolean;
}) {
  const rows = record.health_breakdown ?? [];
  const measured = rows.filter((c) => c.available).length;
  const unmeasured = rows.length - measured;
  return (
    <>
      <ul className="flex flex-col gap-1.5">
        {rows.map((component) => (
          <Row key={component.key} component={component} />
        ))}
      </ul>
      {record.health_score_is_overridden ? (
        <p className="mt-2 text-[11px] text-ink-muted">
          This score was set by hand. The components are what the calculation would have given.
        </p>
      ) : unmeasured > 0 ? (
        <p className="mt-2 text-[11px] text-ink-muted">
          Scored on the {measured} components with data; {unmeasured === 1 ? 'the other is' : `the other ${unmeasured} are`} left
          out rather than counted as zero.
        </p>
      ) : null}
      <ScoredBy rubric={record.health_rubric ?? null} rubricBase={rubricBase} canEditRubric={canEditRubric} />
    </>
  );
}

/**
 * Which scorecard produced this number (FD-8).
 *
 * "Why is this 6.2" should be one click for the person who can answer it, so
 * for someone holding `manage_health_rubric` this is a link to the scorecard
 * itself and for everyone else it is the same sentence as plain text. A link
 * to a page that would refuse them is worse than no link.
 *
 * **Null renders nothing at all** (FD-9), not "Unknown". A score computed
 * before scorecards were configurable, one from a workspace that has published
 * none, and one set by hand all simply have no scorecard to name — and a label
 * saying so would be a line of text on every record in the product that tells
 * nobody anything.
 */
function ScoredBy({
  rubric,
  rubricBase,
  canEditRubric,
}: {
  rubric: ScoredRecord['health_rubric'];
  rubricBase: string;
  canEditRubric: boolean;
}) {
  if (!rubric) return null;

  const label = scoredByLabel(rubric.name, rubric.version);
  return (
    <p className="mt-2 text-[11px] text-ink-muted">
      {canEditRubric ? (
        <Link
          to={`${rubricBase}/${rubric.id}`}
          className={`underline underline-offset-2 hover:text-ink ${FOCUS}`}
        >
          {label}
        </Link>
      ) : (
        label
      )}
    </p>
  );
}
