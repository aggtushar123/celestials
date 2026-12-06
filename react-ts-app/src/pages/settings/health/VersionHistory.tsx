import { useEffect } from 'react';
import { Badge, EmptyState, LoadingState, NUM, SettingsSection, TYPE } from '../../../components/ui';
import { formatDate } from '../../../features/customers/formatters';
import { fetchVersions } from '../../../features/health/healthSlice';
import { DIFF_LABELS, PUBLISHED_BY_SYSTEM, diffVersions } from '../../../features/health/rubricText';
import type { RubricVersionDetail } from '../../../features/health/rubricTypes';
import { useAppDispatch, useAppSelector } from '../../../hooks';

/**
 * Every published version of one scorecard, newest first, and what changed.
 *
 * **The diff is computed here, and the API stores none.** That is deliberate:
 * a stored diff is a second description of the same two versions, and the day
 * it disagrees with them it is the one people believe. Both versions are in
 * the response, so the difference is derived from them and cannot drift.
 *
 * Three kinds of change are named apart rather than as one "changed": added,
 * removed, re-weighted, and separately a moved threshold or a changed
 * missing-data rule. "Support tickets changed" does not say whether somebody
 * switched it on, switched it off, or doubled its weight — and a year later
 * that is exactly the question being asked.
 */
export function VersionHistory({ rubricId }: { rubricId: number }) {
  const dispatch = useAppDispatch();
  const versions = useAppSelector((state) => state.health.versions[rubricId]);

  useEffect(() => {
    if (Number.isFinite(rubricId)) void dispatch(fetchVersions(rubricId));
  }, [dispatch, rubricId]);

  return (
    <SettingsSection
      title="History"
      description="Every publish, and what it changed. A published version is what explains a score recorded at the time, so none of them is ever edited."
      list={versions && versions.length > 0 ? 'Published versions' : undefined}
      state={
        versions === undefined ? (
          <LoadingState label="Loading the history…" count={2} />
        ) : versions.length === 0 ? (
          <EmptyState
            title="Nothing published yet"
            detail="This scorecard is a draft, so it is not scoring anything and there is no history to show."
          />
        ) : undefined
      }
    >
      {(versions ?? []).map((version, index) => (
        <VersionEntry
          key={version.number}
          version={version}
          // The list is newest first, so the one *after* it is the older one.
          previous={versions?.[index + 1]}
        />
      ))}
    </SettingsSection>
  );
}

function VersionEntry({
  version,
  previous,
}: {
  version: RubricVersionDetail;
  previous: RubricVersionDetail | undefined;
}) {
  const diffs = diffVersions(version, previous);
  // `published_at` is a timestamp and `formatDate` takes a date — handed the
  // whole thing it reads "NaN Oct 2026", because it splits on the dashes.
  const published = formatDate(version.published_at.slice(0, 10));
  const who = version.published_by ?? PUBLISHED_BY_SYSTEM;

  return (
    <li className="flex flex-col gap-2 px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <p className={TYPE.label}>
          Version <span className={NUM}>{version.number}</span>
        </p>
        <p className={TYPE.meta}>
          {published} · {who}
        </p>
        <p className={`${TYPE.meta} ${NUM}`}>
          Good {version.bands.good_min} · Average {version.bands.average_min}
        </p>
      </div>

      {/* An empty note renders nothing at all, not "No note": a line saying
          somebody declined to explain themselves is noise. */}
      {version.note ? <p className={`${TYPE.body} max-w-[68ch]`}>{version.note}</p> : null}

      {diffs.length > 0 ? (
        <ul className="flex flex-wrap gap-1.5" aria-label={`What version ${version.number} changed`}>
          {diffs.map((diff) => (
            <li key={`${diff.kind}-${diff.key}`}>
              <Badge tone="neutral">
                {DIFF_LABELS[diff.kind]}: {diff.label}
              </Badge>
            </li>
          ))}
        </ul>
      ) : previous ? (
        // Published with no component change at all: a band moved, which
        // changes what scores are *called* and nothing else. Worth saying,
        // because otherwise the entry looks like a publish that did nothing.
        <p className={TYPE.meta}>No component changed — only the bands.</p>
      ) : null}
    </li>
  );
}
