import { useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Plus } from 'lucide-react';
import {
  BUTTON,
  DANGER,
  ErrorState,
  FIELD_ERROR,
  INPUT,
  INVALID,
  LoadingState,
  NUM,
  PRIMARY,
  Select,
  SettingsFrame,
  SettingsNote,
  SettingsRow,
  SettingsSection,
  Switch,
  TYPE,
} from '../../../components/ui';
import {
  clearPreview,
  fetchCatalogue,
  fetchRubric,
  fetchVersions,
  previewRubric,
  publishRubric,
  saveComponents,
  saveRubric,
} from '../../../features/health/healthSlice';
import {
  MISSING_DATA_LABEL,
  RECORD_NOUN,
  WHEN_MISSING_HELP,
  WHEN_MISSING_LABELS,
  bandError,
  canPreview,
  canPublish,
  draftErrors,
  draftFromRubric,
  enabledCount,
  shareOf,
  toWriteRows,
} from '../../../features/health/rubricText';
import type { DraftRow } from '../../../features/health/rubricText';
import {
  ADD_MODULE,
  BAD_AT_LABEL,
  GOOD_AT_LABEL,
  MODULES_EMPTY,
  MODULES_INTRO,
  hasFlag,
  hasWindow,
  lockedPresetsSentence,
  measureOf,
  moduleDraftFromRubric,
  moduleErrors,
  moduleSentence,
  moduleWriteRows,
  newModule,
  sourceUnmeasuredNote,
} from '../../../features/health/moduleText';
import type { ModuleDraft, ModuleForm } from '../../../features/health/moduleText';
import type {
  CatalogueEntry,
  ModuleCatalogue,
  RubricBands,
  WhenMissing,
} from '../../../features/health/rubricTypes';
import { useAppDispatch, useAppSelector, useCapability } from '../../../hooks';
import { PreviewSheet } from './PreviewSheet';
import { VersionHistory } from './VersionHistory';
import { settingsTitle } from '../workspaceSettingsNav';

/**
 * One scorecard: what it measures, what each part weighs, and where Good
 * starts.
 *
 * **Share is the number on show, weight is the input (FD-1).** A raw weight
 * means nothing on its own once no total is required — 4.0 of what? — so each
 * row reads its share of the enabled total, recomputed from the rows being
 * edited rather than from a server response one keystroke out of date.
 *
 * **Every catalogue entry gets a row, on or off.** The API sends only the
 * enabled ones, so a screen built from the response would hide what this
 * workspace is *not* measuring, and the only way to add something would be to
 * remember it exists.
 *
 * **Preview saves first, then previews.** The server's preview scores the
 * stored working definition and takes no body, so previewing an unsaved draft
 * would preview the wrong scorecard. Saving changes no score — publishing is
 * the only write that does — which is what makes it safe to fold into the
 * button, and the footer says so.
 */
export function RubricEditor() {
  const { id } = useParams<{ id: string }>();
  const rubricId = Number(id);
  const dispatch = useAppDispatch();
  const canWrite = useCapability('manage_health_rubric');

  const catalogue = useAppSelector((state) => state.health.catalogue);
  const moduleCatalogue = useAppSelector((state) => state.health.moduleCatalogue);
  const rubric = useAppSelector((state) => state.health.rubric);
  const loading = useAppSelector((state) => state.health.rubricLoading);
  const refusal = useAppSelector((state) => state.health.rubricError);
  const preview = useAppSelector((state) => state.health.preview);
  const previewLoading = useAppSelector((state) => state.health.previewLoading);
  const previewError = useAppSelector((state) => state.health.previewError);

  /**
   * The user's edits, if they have made any to *this* scorecard.
   *
   * Derived-with-an-override rather than seeded in an effect. The obvious
   * shape — an effect that copies the loaded scorecard into state — calls
   * setState during render and throws the draft away whenever anything else
   * in the slice moves. Here the untouched draft is simply computed from the
   * response, and `edit` takes over the moment somebody types. It carries the
   * rubric id so a different scorecard cannot inherit the last one's edits.
   */
  const [edit, setEdit] = useState<{
    id: number;
    draft: DraftRow[];
    modules: ModuleDraft[];
    bands: RubricBands;
    editedSincePreview: boolean;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);

  useEffect(() => {
    if (Number.isFinite(rubricId)) void dispatch(fetchRubric(rubricId));
    if (catalogue.length === 0) void dispatch(fetchCatalogue());
  }, [dispatch, rubricId, catalogue.length]);

  const seeded = useMemo(() => {
    if (!rubric || catalogue.length === 0) return null;
    return {
      draft: draftFromRubric(catalogue, rubric.applies_to, rubric.components),
      modules: moduleDraftFromRubric(moduleCatalogue, rubric.components),
      bands: rubric.bands,
    };
  }, [rubric, catalogue, moduleCatalogue]);

  const live = rubric && edit && edit.id === rubric.id ? edit : null;
  const draft = live?.draft ?? seeded?.draft ?? null;
  const modules = live?.modules ?? seeded?.modules ?? null;
  const bands = live?.bands ?? seeded?.bands ?? null;
  const editedSincePreview = live?.editedSincePreview ?? false;

  // One total: a module's weight is relative to the components' and theirs to it.
  const shares = useMemo(
    () => (draft && modules ? shareOf([...draft, ...modules].filter((row) => row.enabled)) : {}),
    [draft, modules],
  );
  const rowErrors = useMemo(
    () => ({
      ...(draft ? draftErrors(catalogue, draft) : {}),
      ...(modules ? moduleErrors(moduleCatalogue, modules) : {}),
    }),
    [catalogue, draft, moduleCatalogue, modules],
  );
  const bandProblem = bands ? bandError(bands) : null;
  const enabled = (draft ? enabledCount(draft) : 0) + (modules ?? []).filter((row) => row.enabled).length;

  /** Record an edit, and invalidate the preview — it was evidence about the
   *  set it ran against, and this is no longer that set (FD-2). */
  const touch = (next: { draft?: DraftRow[]; modules?: ModuleDraft[]; bands?: RubricBands }) => {
    if (!rubric || !draft || !modules || !bands) return;
    setEdit({
      id: rubric.id,
      draft: next.draft ?? draft,
      modules: next.modules ?? modules,
      bands: next.bands ?? bands,
      editedSincePreview: true,
    });
    dispatch(clearPreview());
  };

  const update = (key: string, patch: Partial<DraftRow>) => {
    if (!draft) return;
    touch({ draft: draft.map((row) => (row.key === key ? { ...row, ...patch } : row)) });
  };

  const updateModule = (key: string, patch: Partial<ModuleDraft>) => {
    if (!modules) return;
    touch({ modules: modules.map((row) => (row.key === key ? { ...row, ...patch } : row)) });
  };

  const blocked = Object.keys(rowErrors).length > 0 || Boolean(bandProblem);

  const save = async () => {
    if (!draft || !modules || !bands) return false;
    const rows = toWriteRows(draft);
    const components = await dispatch(
      saveComponents({ id: rubricId, components: [...rows, ...moduleWriteRows(modules, rows.length)] }),
    );
    if (!saveComponents.fulfilled.match(components)) return false;
    if (bands.good_min !== rubric?.bands.good_min || bands.average_min !== rubric?.bands.average_min) {
      const saved = await dispatch(saveRubric({ id: rubricId, body: { bands } }));
      if (!saveRubric.fulfilled.match(saved)) return false;
    }
    return true;
  };

  const runPreview = async () => {
    if (blocked) return;
    setBusy(true);
    const saved = await save();
    if (!saved) {
      setBusy(false);
      return;
    }
    const result = await dispatch(previewRubric(rubricId));
    setBusy(false);
    if (previewRubric.fulfilled.match(result)) {
      setEdit((prev) => (prev ? { ...prev, editedSincePreview: false } : prev));
      setSheetOpen(true);
    }
  };

  const runPublish = async (note: string) => {
    setBusy(true);
    const result = await dispatch(publishRubric({ id: rubricId, note }));
    setBusy(false);
    if (publishRubric.fulfilled.match(result)) {
      setSheetOpen(false);
      // The draft is dropped rather than kept: what was just published *is*
      // the scorecard now, so the re-fetched one is the truth and holding a
      // copy of it would only be a copy that can go stale.
      setEdit(null);
      void dispatch(fetchRubric(rubricId));
      // And the history, or the section below still lists yesterday's
      // versions and the publish the user just made is nowhere on screen
      // until they reload the page.
      void dispatch(fetchVersions(rubricId));
    }
  };

  const gate = canPublish({
    hasPreviewed: Boolean(preview),
    editedSincePreview,
    // The server's flag *or* an unsaved edit. On its own the flag is the
    // state of the last save, so a freshly published scorecard that has just
    // been edited would read "There are no unpublished changes" at the moment
    // the user had changed something — true of the server, and nonsense on
    // the screen.
    hasUnpublishedChanges: (rubric?.has_unpublished_changes ?? false) || editedSincePreview,
    enabledCount: enabled,
    isBusy: busy,
    canWrite,
  });
  const previewAllowed =
    canPreview({ enabledCount: enabled, isBusy: busy, canWrite }) && !blocked;

  if (loading && !rubric) {
    return (
      <SettingsFrame title={settingsTitle('/settings/health')}>
        <LoadingState label="Loading the scorecard…" />
      </SettingsFrame>
    );
  }
  if (!rubric || !draft || !modules || !bands) {
    return (
      <SettingsFrame title={settingsTitle('/settings/health')}>
        <ErrorState
          message={refusal ?? 'Could not load that scorecard.'}
          onRetry={() => void dispatch(fetchRubric(rubricId))}
        />
      </SettingsFrame>
    );
  }

  return (
    <SettingsFrame
      title={rubric.name}
      intro={
        rubric.is_default
          ? `Every ${RECORD_NOUN[rubric.applies_to].one} no segment scorecard claims is scored by this one.`
          : `${RECORD_NOUN[rubric.applies_to].many} in ${rubric.segment?.name ?? 'this segment'} are scored by this one, ahead of the default.`
      }
      note={
        canWrite ? null : (
          <SettingsNote icon="lock">
            You can see how this scorecard works, but not change it.
          </SettingsNote>
        )
      }
    >
      <SettingsSection
        title="Components"
        description="Switch on what health should mean here. Weights are relative — the share beside each one is what it actually counts for."
        list="Components"
        footer={
          canWrite ? (
            <>
              <p className={`mr-auto ${TYPE.bodyMuted}`} role="status">
                {busy ? 'Working…' : gate.hint}
              </p>
              <button
                type="button"
                onClick={() => void runPreview()}
                aria-disabled={!previewAllowed || undefined}
                className={BUTTON}
              >
                Preview changes
              </button>
              <button
                type="button"
                onClick={() => setSheetOpen(true)}
                aria-disabled={!gate.allowed || undefined}
                className={PRIMARY}
              >
                Publish
              </button>
            </>
          ) : undefined
        }
      >
        {draft.map((row) => {
          const entry = catalogue.find((item) => item.key === row.key);
          if (!entry) return null;
          return (
            <ComponentRow
              key={row.key}
              entry={entry}
              row={row}
              share={shares[row.key] ?? 0}
              error={rowErrors[row.key]}
              canWrite={canWrite}
              onChange={(patch) => update(row.key, patch)}
            />
          );
        })}
      </SettingsSection>

      {moduleCatalogue ? (
        <SettingsSection
          title="Modules"
          description={MODULES_INTRO}
          list={modules.length > 0 ? 'Modules' : undefined}
          state={modules.length === 0 ? <p className={`px-4 py-3 ${TYPE.bodyMuted}`}>{MODULES_EMPTY}</p> : undefined}
          footer={
            <>
              <p className={`mr-auto min-w-0 ${TYPE.meta}`}>{lockedPresetsSentence(moduleCatalogue)}</p>
              {canWrite ? (
                <button
                  type="button"
                  className={`${BUTTON} shrink-0 whitespace-nowrap`}
                  onClick={() => touch({ modules: [...modules, newModule(modules.map((row) => row.key))] })}
                >
                  <Plus size={16} aria-hidden="true" />
                  {ADD_MODULE}
                </button>
              ) : null}
            </>
          }
        >
          {modules.map((row) => (
            <ModuleRow
              key={row.key}
              catalogue={moduleCatalogue}
              row={row}
              share={shares[row.key] ?? 0}
              error={rowErrors[row.key]}
              canWrite={canWrite}
              onChange={(patch) => updateModule(row.key, patch)}
              onRemove={() => touch({ modules: modules.filter((other) => other.key !== row.key) })}
            />
          ))}
        </SettingsSection>
      ) : null}

      <SettingsSection
        title="Bands"
        description="Where Good starts and where Average starts, on the 0–10 scale. Moving these changes what scores are called, not the scores themselves."
      >
        <SettingsRow label="Good starts at" htmlFor="band-good" error={bandProblem ?? undefined} errorId="band-error">
          <input
            id="band-good"
            type="number"
            step="0.1"
            min={0}
            max={10}
            value={bands.good_min}
            disabled={!canWrite}
            aria-invalid={bandProblem ? true : undefined}
            aria-describedby={bandProblem ? 'band-error' : undefined}
            onChange={(event) => touch({ bands: { ...bands, good_min: event.target.value } })}
            className={`${bandProblem ? `${INPUT} ${INVALID}` : INPUT} ${NUM}`}
          />
        </SettingsRow>
        <SettingsRow label="Average starts at" htmlFor="band-average">
          <input
            id="band-average"
            type="number"
            step="0.1"
            min={0}
            max={10}
            value={bands.average_min}
            disabled={!canWrite}
            onChange={(event) => touch({ bands: { ...bands, average_min: event.target.value } })}
            className={`${INPUT} ${NUM}`}
          />
        </SettingsRow>
      </SettingsSection>

      <VersionHistory rubricId={rubricId} />

      {refusal ? (
        <p role="alert" className={FIELD_ERROR}>
          {refusal}
        </p>
      ) : null}

      {sheetOpen ? (
        <PreviewSheet
          recordNoun={RECORD_NOUN[rubric.applies_to].one}
          preview={preview}
          loading={previewLoading}
          error={previewError}
          busy={busy}
          canPublish={gate.allowed}
          publishHint={gate.hint}
          onPublish={(note) => void runPublish(note)}
          onClose={() => setSheetOpen(false)}
        />
      ) : null}
    </SettingsFrame>
  );
}

/**
 * One catalogue entry as a row: the switch and its share on the first line,
 * then the controls that only matter once it is on.
 *
 * An unavailable entry (FD-3) renders with its reason and a switch that
 * cannot be turned on — rendered rather than hidden, because a hidden entry
 * is a decision nobody is reminded of.
 */
function ComponentRow({
  entry,
  row,
  share,
  error,
  canWrite,
  onChange,
}: {
  entry: CatalogueEntry;
  row: DraftRow;
  share: number;
  error?: string;
  canWrite: boolean;
  onChange: (patch: Partial<DraftRow>) => void;
}) {
  const weightId = `weight-${row.key}`;
  const missingId = `missing-${row.key}`;
  const errorId = `error-${row.key}`;
  const unavailable = !entry.available;

  return (
    <li className="flex flex-col gap-3 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <Switch
            checked={row.enabled}
            disabled={!canWrite || unavailable}
            onChange={(next) => onChange({ enabled: next })}
          >
            {entry.label}
          </Switch>
          <p className={TYPE.meta}>
            {unavailable ? entry.unavailable_reason || 'Not available yet' : entry.description}
          </p>
        </div>
        {row.enabled ? (
          <div className="flex items-center gap-3">
            <label htmlFor={weightId} className={TYPE.label}>
              Weight
            </label>
            <input
              id={weightId}
              value={row.weight}
              disabled={!canWrite}
              inputMode="decimal"
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => onChange({ weight: event.target.value })}
              className={`${error ? `${INPUT} ${INVALID}` : INPUT} w-24 ${NUM}`}
            />
            {/* The number on show (FD-1). Live from the rows being edited. */}
            <p className={`${TYPE.body} ${NUM} w-16 text-right`} aria-label={`${entry.label} share`}>
              {share.toFixed(1)}%
            </p>
          </div>
        ) : null}
      </div>

      {row.enabled ? (
        <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-start sm:gap-6">
          {entry.settings.map((field) => (
            <div key={field.key} className="flex flex-col gap-1">
              <label htmlFor={`${row.key}-${field.key}`} className={TYPE.label}>
                {field.label}
              </label>
              <input
                id={`${row.key}-${field.key}`}
                type="number"
                min={field.min}
                max={field.max}
                value={row.settings[field.key]}
                disabled={!canWrite}
                onChange={(event) =>
                  onChange({ settings: { ...row.settings, [field.key]: Number(event.target.value) } })
                }
                className={`${INPUT} w-28 ${NUM}`}
              />
              <p className={TYPE.meta}>
                {field.min}–{field.max}
              </p>
            </div>
          ))}
          <div className="flex min-w-0 flex-col gap-1">
            <Select
              id={missingId}
              label={MISSING_DATA_LABEL}
              value={row.when_missing}
              onChange={(next) => onChange({ when_missing: next as WhenMissing })}
              disabled={!canWrite}
              describedBy={`${missingId}-help`}
              options={(Object.keys(WHEN_MISSING_LABELS) as WhenMissing[]).map((value) => ({
                value,
                label: WHEN_MISSING_LABELS[value],
              }))}
            />
            <p id={`${missingId}-help`} className={`${TYPE.meta} max-w-[52ch]`}>
              {WHEN_MISSING_HELP[row.when_missing]}
            </p>
          </div>
        </div>
      ) : null}

      {error ? (
        <p id={errorId} role="alert" className={FIELD_ERROR}>
          {error}
        </p>
      ) : null}
    </li>
  );
}

/**
 * One module: a connector's ready-made one behind a switch, or the
 * workspace's own with every part of its definition editable.
 *
 * The sentence under the name reads the definition back, because a measure
 * assembled from dropdowns is only trustworthy if it can be said aloud.
 */
function ModuleRow({
  catalogue,
  row,
  share,
  error,
  canWrite,
  onChange,
  onRemove,
}: {
  catalogue: ModuleCatalogue;
  row: ModuleDraft;
  share: number;
  error?: string;
  canWrite: boolean;
  onChange: (patch: Partial<ModuleDraft>) => void;
  onRemove: () => void;
}) {
  const id = (part: string) => `${row.key}-${part}`;
  const errorId = id('error');
  const { form } = row;
  const name = form.name.trim() || 'New module';
  const measure = measureOf(catalogue, form.measure);
  const locked = Boolean(row.unavailable);
  const setForm = (patch: Partial<ModuleForm>) => onChange({ form: { ...form, ...patch } });
  const numberField = (part: 'window_days' | 'bad_at' | 'good_at', label: string, hint: string) => (
    <div className="flex flex-col gap-1">
      <label htmlFor={id(part)} className={TYPE.label}>
        {label}
      </label>
      <input
        id={id(part)}
        value={form[part]}
        disabled={!canWrite}
        inputMode="decimal"
        onChange={(event) => setForm({ [part]: event.target.value })}
        className={`${INPUT} w-28 ${NUM}`}
      />
      <p className={TYPE.meta}>{hint}</p>
    </div>
  );

  return (
    <li className="flex flex-col gap-3 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          {row.preset ? (
            <Switch
              checked={row.enabled}
              disabled={!canWrite || (locked && !row.enabled)}
              onChange={(next) => onChange({ enabled: next })}
            >
              {name}
            </Switch>
          ) : (
            <p className={TYPE.title}>{name}</p>
          )}
          <p className={`${TYPE.meta} max-w-[72ch]`}>
            {locked ? `${row.unavailable}. ` : ''}
            {row.enabled ? moduleSentence(catalogue, form) : row.description}
          </p>
        </div>
        {row.enabled ? (
          <div className="flex items-center gap-3">
            <label htmlFor={id('weight')} className={TYPE.label}>
              Weight
            </label>
            <input
              id={id('weight')}
              value={row.weight}
              disabled={!canWrite}
              inputMode="decimal"
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => onChange({ weight: event.target.value })}
              className={`${INPUT} w-24 ${NUM}`}
            />
            <p className={`${TYPE.body} ${NUM} w-16 text-right`} aria-label={`${name} share`}>
              {share.toFixed(1)}%
            </p>
          </div>
        ) : null}
      </div>

      {row.enabled ? (
        <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-start sm:gap-6">
          {row.preset ? null : (
            <>
              <div className="flex flex-col gap-1">
                <label htmlFor={id('name')} className={TYPE.label}>
                  Name
                </label>
                <input
                  id={id('name')}
                  value={form.name}
                  disabled={!canWrite}
                  maxLength={catalogue.name_max}
                  onChange={(event) => setForm({ name: event.target.value })}
                  className={`${INPUT} w-56`}
                />
              </div>
              <Select
                id={id('measure')}
                label="Measure"
                value={form.measure}
                disabled={!canWrite}
                onChange={(next) => setForm({ measure: next, flag: hasFlag(next) ? form.flag : '' })}
                options={catalogue.measures.map(({ value, label }) => ({ value, label }))}
              />
              {hasFlag(form.measure) ? (
                <Select
                  id={id('flag')}
                  label="Risk flag"
                  value={form.flag}
                  disabled={!canWrite}
                  onChange={(next) => setForm({ flag: next })}
                  options={[{ value: '', label: 'Choose one' }, ...catalogue.flags]}
                />
              ) : null}
              <Select
                id={id('kind')}
                label="Of"
                value={form.kind}
                disabled={!canWrite}
                onChange={(next) => setForm({ kind: next })}
                options={catalogue.kinds}
              />
              <div className="flex min-w-0 flex-col gap-1">
                <Select
                  id={id('source')}
                  label="From"
                  value={form.source}
                  disabled={!canWrite}
                  describedBy={form.source ? id('source-help') : undefined}
                  onChange={(next) => setForm({ source: next })}
                  options={catalogue.sources
                    .filter((source) => source.connected || source.value === form.source)
                    .map(({ value, label }) => ({ value, label }))}
                />
                {form.source ? (
                  <p id={id('source-help')} className={`${TYPE.meta} max-w-[40ch]`}>
                    {sourceUnmeasuredNote(catalogue.horizon_days)}
                  </p>
                ) : null}
              </div>
            </>
          )}
          {hasWindow(form.measure) ? numberField('window_days', 'Over the last (days)', `1–${catalogue.horizon_days}`) : null}
          {numberField('bad_at', BAD_AT_LABEL, measure ? `${measure.min}–${measure.max} ${measure.unit}` : '')}
          {numberField('good_at', GOOD_AT_LABEL, measure ? `${measure.min}–${measure.max} ${measure.unit}` : '')}
          <div className="flex min-w-0 flex-col gap-1">
            <Select
              id={id('missing')}
              label={MISSING_DATA_LABEL}
              value={row.when_missing}
              onChange={(next) => onChange({ when_missing: next as WhenMissing })}
              disabled={!canWrite}
              describedBy={id('missing-help')}
              options={(Object.keys(WHEN_MISSING_LABELS) as WhenMissing[]).map((value) => ({
                value,
                label: WHEN_MISSING_LABELS[value],
              }))}
            />
            <p id={id('missing-help')} className={`${TYPE.meta} max-w-[52ch]`}>
              {WHEN_MISSING_HELP[row.when_missing]}
            </p>
          </div>
          {!row.preset && canWrite ? (
            <button
              type="button"
              aria-label={`Remove ${name}`}
              className={`${DANGER} sm:ml-auto sm:self-end`}
              onClick={onRemove}
            >
              Remove
            </button>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <p id={errorId} role="alert" className={FIELD_ERROR}>
          {error}
        </p>
      ) : null}
    </li>
  );
}
