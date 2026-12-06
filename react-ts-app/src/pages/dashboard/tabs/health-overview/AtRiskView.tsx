import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  HealthBadge,
  LoadingState,
  NUM,
  ScrollTable,
  SegmentedControl,
  TABLE,
  TD,
  TD_NUM,
  TH,
  TYPE,
} from '../../../../components/ui';
import { ApiError, apiFetch } from '../../../../lib/apiClient';
import {
  ACCOUNTS_FILTER_NOTE,
  AT_RISK_EMPTY_DETAIL,
  AT_RISK_INTRO,
  SOURCE_LABEL,
  SOURCE_NOTE,
  atRiskPath,
  chanceOf,
  countLine,
  driversLine,
  recordPath,
  withinBook,
} from '../../../../features/health/atRisk';
import type { AtRiskResponse } from '../../../../features/health/atRisk';
import type { RubricAppliesTo } from '../../../../features/health/rubricTypes';
import { formatDate } from '../../../../features/customers/formatters';
import { useAppSelector } from '../../../../hooks';
import { useHealthOverview } from './useHealthOverview';

const SCOPES: { value: RubricAppliesTo; label: string }[] = [
  { value: 'organization', label: 'Organizations' },
  { value: 'account', label: 'Accounts' },
];

type Loaded = { scope: RubricAppliesTo; data: AtRiskResponse | null; error: string | null };

/**
 * Who is most likely to churn, and why (live health, delivery 5).
 *
 * The ranking and the reasons come from the server: the workspace's own
 * churn model where it has one, the stated-assumption estimate otherwise,
 * and every row says which. Organizations follow the page's filter bar by
 * being narrowed to the book it shows; the server has already left out
 * anything the reader may not open.
 */
export function AtRiskView() {
  const [scope, setScope] = useState<RubricAppliesTo>('organization');
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [attempt, setAttempt] = useState(0);
  const { rows: book, hasLoaded } = useHealthOverview();
  const filters = useAppSelector((state) => state.health.filters);
  const filtered = Boolean(filters.owner || filters.lifecycle || filters.account);

  useEffect(() => {
    let current = true;
    apiFetch<AtRiskResponse>(atRiskPath(scope))
      .then((data) => {
        if (current) setLoaded({ scope, data, error: null });
      })
      .catch((err: unknown) => {
        const message = err instanceof ApiError ? err.message : 'Could not load the at risk list.';
        if (current) setLoaded({ scope, data: null, error: message });
      });
    return () => {
      current = false;
    };
  }, [scope, attempt]);

  const bookIds = useMemo(
    () => (scope === 'organization' && filtered && hasLoaded ? new Set(book.map((row) => row.id)) : null),
    [scope, filtered, hasLoaded, book],
  );

  const ready = loaded && loaded.scope === scope ? loaded : null;
  const rows = useMemo(() => (ready?.data ? withinBook(ready.data.results, bookIds) : []), [ready, bookIds]);
  const count = ready?.data ? (bookIds ? rows.length : ready.data.count) : 0;
  const usesModel = rows.some((row) => row.source === 'model');
  const usesEstimate = rows.some((row) => row.source === 'estimate');

  return (
    <div className="flex w-full flex-col gap-4 pb-12">
      <div className="flex flex-wrap items-center justify-between gap-3 px-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className={TYPE.title}>{ready?.data ? countLine(count, scope) : 'At risk'}</h2>
          <p className={TYPE.bodyMuted}>{AT_RISK_INTRO}</p>
        </div>
        <SegmentedControl label="Show" options={SCOPES} value={scope} onChange={setScope} />
      </div>

      <Card pad="none">
        {!ready ? (
          <LoadingState label="Loading the at risk list…" />
        ) : ready.error ? (
          <ErrorState message={ready.error} onRetry={() => setAttempt((n) => n + 1)} />
        ) : rows.length === 0 ? (
          <EmptyState title={countLine(0, scope)} detail={AT_RISK_EMPTY_DETAIL} />
        ) : (
          <ScrollTable>
            <table className={TABLE}>
              <thead>
                <tr>
                  <th scope="col" className={TH}>
                    {scope === 'account' ? 'Account' : 'Organization'}
                  </th>
                  <th scope="col" className={`${TH} whitespace-nowrap text-right`}>
                    Chance of churn
                  </th>
                  <th scope="col" className={TH}>
                    Based on
                  </th>
                  <th scope="col" className={TH}>
                    Why
                  </th>
                  <th scope="col" className={TH}>
                    Health
                  </th>
                  <th scope="col" className={TH}>
                    Renewal
                  </th>
                  <th scope="col" className={TH}>
                    Owner
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((row) => (
                  <tr key={row.id}>
                    <th scope="row" className={`${TD} min-w-40 font-semibold`}>
                      <Link to={recordPath(scope, row.id)} className="text-ink hover:underline">
                        {row.name}
                      </Link>
                    </th>
                    <td className={TD_NUM}>{chanceOf(row.probability)}</td>
                    <td className={TD}>
                      <Badge>{SOURCE_LABEL[row.source]}</Badge>
                    </td>
                    {/* Wide enough to read: on a phone the table scrolls sideways instead. */}
                    <td className={`${TD} min-w-64 text-ink-muted`}>{driversLine(row.drivers)}</td>
                    <td className={TD}>
                      <span className="inline-flex items-center gap-2">
                        <HealthBadge band={row.health_category} />
                        <span className={NUM}>{row.health_score}</span>
                      </span>
                    </td>
                    <td className={`${TD} ${NUM} whitespace-nowrap`}>
                      {row.renewal_date ? formatDate(row.renewal_date) : '—'}
                    </td>
                    <td className={`${TD} whitespace-nowrap`}>{row.owner?.name ?? 'Unassigned'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollTable>
        )}
      </Card>

      {rows.length > 0 ? (
        <div className={`flex flex-col gap-1 px-2 ${TYPE.meta}`}>
          {usesModel ? (
            <p>
              <span className="font-semibold">{SOURCE_LABEL.model}.</span> {SOURCE_NOTE.model}
            </p>
          ) : null}
          {usesEstimate ? (
            <p>
              <span className="font-semibold">{SOURCE_LABEL.estimate}.</span> {SOURCE_NOTE.estimate}
            </p>
          ) : null}
          {scope === 'account' && filtered ? <p>{ACCOUNTS_FILTER_NOTE}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
