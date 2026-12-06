import { useEffect, useMemo, useState } from 'react';
import { Plus } from 'lucide-react';
import {
  Badge,
  BUTTON,
  EmptyState,
  ErrorState,
  ListRow,
  LoadingState,
  NUM,
  PRIMARY,
  SettingsFrame,
  SettingsNote,
  SettingsSection,
  Switch,
  TYPE,
} from '../../components/ui';
import { archiveRubric, fetchCatalogue, fetchRubrics } from '../../features/health/healthSlice';
import {
  ACCOUNT_DRAFT_NOTE,
  ARCHIVED_BADGE,
  DEFAULT_BADGE,
  DRAFT_BADGE,
  RECORD_NOUN,
  RESOLUTION_ORDER_NOTE,
  RUBRIC_BASE,
  UNPUBLISHED_BADGE,
  orderForResolution,
  statusLine,
} from '../../features/health/rubricText';
import type { RubricAppliesTo, RubricSummary } from '../../features/health/rubricTypes';
import { useAppDispatch, useAppSelector, useCapability } from '../../hooks';
import { NewRubricForm } from './health/NewRubricForm';
import { settingsTitle } from './workspaceSettingsNav';

/**
 * Settings › Health scoring: what a health score means in this workspace.
 *
 * Health used to be five components at five fixed weights, the same for every
 * customer of Alfred. Different companies measure it differently (one lives
 * on NPS, another on seat utilisation, another on how recently anyone called),
 * so the components, their weights, their thresholds and the band cutoffs are
 * this workspace's own configuration now.
 *
 * **Everyone can read this page; only `manage_health_rubric` can change it.**
 * Not an oversight: a CSM has to be able to open a scorecard and see why a
 * customer scores what it does. A screen that hides the explanation from the
 * people who answer for the number is a worse product than one that shows it
 * read-only.
 *
 * The order on screen is the order that matters. Resolution reads segment
 * scorecards highest priority first and falls back to the default, so the list
 * is the explanation of which one wins. That is why it says so in a line
 * above itself rather than in a tooltip, and why the order is derived from the
 * rows rather than taken on trust from the response.
 *
 * One record type per tab (`appliesTo`): Organizations and, since delivery 2,
 * Accounts. The two never compete for a record, so each tab lists only its
 * own. On the Accounts tab, while the default is still a draft, a note says
 * why nothing scores an Account yet (`ACCOUNT_DRAFT_NOTE`).
 */
export function HealthScoringPage({ appliesTo = 'organization' }: { appliesTo?: RubricAppliesTo }) {
  const dispatch = useAppDispatch();
  const canWrite = useCapability('manage_health_rubric');
  const rubrics = useAppSelector((state) => state.health.rubrics);
  const isLoading = useAppSelector((state) => state.health.rubricsLoading);
  const error = useAppSelector((state) => state.health.rubricError);
  const catalogueLoaded = useAppSelector((state) => state.health.catalogue.length > 0);
  const [showArchived, setShowArchived] = useState(false);
  const [adding, setAdding] = useState(false);
  const noun = RECORD_NOUN[appliesTo];

  useEffect(() => {
    void dispatch(fetchRubrics({ includeArchived: showArchived, appliesTo }));
    // The catalogue is fetched here rather than in the editor: the list reads
    // it to say how many components a scorecard has, and fetching it once on
    // the parent means opening a scorecard does not wait on a second request.
    if (!catalogueLoaded) void dispatch(fetchCatalogue());
  }, [dispatch, showArchived, catalogueLoaded, appliesTo]);

  // Filtered as well as fetched by type: switching tabs shows the previous
  // tab's rows for the moment before the new list lands, and those must not
  // be listed under the wrong heading.
  const ordered = useMemo(
    () => orderForResolution(rubrics.filter((rubric) => rubric.applies_to === appliesTo)),
    [rubrics, appliesTo],
  );
  const visible = showArchived ? ordered : ordered.filter((rubric) => !rubric.is_archived);
  const defaultIsDraft = visible.some((rubric) => rubric.is_default && rubric.status === 'draft');
  const retry = () => {
    void dispatch(fetchRubrics({ includeArchived: showArchived, appliesTo }));
  };

  const state = isLoading ? (
    <LoadingState label="Loading scorecards…" />
  ) : error ? (
    <ErrorState message={error} onRetry={retry} />
  ) : visible.length === 0 ? (
    <EmptyState
      title="No scorecards yet"
      detail={
        appliesTo === 'account'
          ? 'This workspace has no Account scorecard, so Account scores are stored rather than computed.'
          : 'This workspace has no Organization scorecard, so health is scored the way Alfred ships it.'
      }
    />
  ) : undefined;

  return (
    <SettingsFrame
      title={settingsTitle('/settings/health')}
      intro={`What a health score is made of for this workspace. ${noun.many} are scored by the default scorecard unless a segment scorecard outranks it.`}
      note={
        canWrite ? null : (
          <SettingsNote icon="lock">
            You can see how health is scored, but not change it. Ask someone who manages health
            scoring.
          </SettingsNote>
        )
      }
    >
      {appliesTo === 'account' && defaultIsDraft ? <SettingsNote icon="info">{ACCOUNT_DRAFT_NOTE}</SettingsNote> : null}
      <SettingsSection
        title={`${noun.one} scorecards`}
        description={RESOLUTION_ORDER_NOTE}
        action={
          <>
            <Switch checked={showArchived} onChange={setShowArchived}>
              Show archived
            </Switch>
            {canWrite ? (
              <button type="button" onClick={() => setAdding(true)} className={PRIMARY}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                New scorecard
              </button>
            ) : null}
          </>
        }
        list={state ? undefined : `${noun.one} scorecards`}
        state={state}
      >
        {visible.map((rubric) => (
          <RubricListRow key={rubric.id} rubric={rubric} canWrite={canWrite} />
        ))}
      </SettingsSection>

      {adding ? (
        <NewRubricForm
          appliesTo={appliesTo}
          onClose={() => setAdding(false)}
          onCreated={() => {
            setAdding(false);
            void dispatch(fetchRubrics({ includeArchived: showArchived, appliesTo }));
          }}
        />
      ) : null}
    </SettingsFrame>
  );
}

/**
 * One scorecard. The meta line is what decides the question a reader came
 * with (which one scores a given record), so it carries the segment and the
 * priority rather than hiding them behind the row.
 */
function RubricListRow({ rubric, canWrite }: { rubric: RubricSummary; canWrite: boolean }) {
  const dispatch = useAppDispatch();
  const meta = rubric.is_default
    ? 'Everything no segment scorecard claims'
    : `${rubric.segment?.name ?? 'No segment'} · Priority ${rubric.priority}`;

  return (
    <ListRow
      title={rubric.name}
      meta={meta}
      href={`${RUBRIC_BASE[rubric.applies_to]}/${rubric.id}`}
      cells={[<span key="status" className={`${TYPE.meta} ${NUM}`}>{statusLine(rubric)}</span>]}
      trailing={
        <>
          {/* At most two badges on a row (UI foundations §7), and never one
              that restates the page. "Default" earns its place because it is
              the answer to "what scores the rest of the book". */}
          {rubric.is_archived ? <Badge tone="neutral">{ARCHIVED_BADGE}</Badge> : null}
          {!rubric.is_archived && rubric.status === 'draft' ? <Badge tone="neutral">{DRAFT_BADGE}</Badge> : null}
          {!rubric.is_archived && rubric.status === 'published' && rubric.has_unpublished_changes ? (
            <Badge tone="warning">{UNPUBLISHED_BADGE}</Badge>
          ) : null}
          {rubric.is_default ? <Badge tone="neutral">{DEFAULT_BADGE}</Badge> : null}
        </>
      }
      actions={
        // No archive control on the default (HRA-7): a workspace always has
        // one, so the server refuses it, and a button that will be refused is
        // worse than no button.
        canWrite && !rubric.is_default && !rubric.is_archived ? (
          <button
            type="button"
            onClick={() => void dispatch(archiveRubric(rubric.id))}
            className={BUTTON}
          >
            Archive
          </button>
        ) : null
      }
    />
  );
}
