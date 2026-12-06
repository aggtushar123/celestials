import { useEffect, useId, useState } from 'react';
import {
  BUTTON,
  FIELD_ERROR,
  INPUT,
  INVALID,
  PRIMARY,
  Select,
  SettingsRow,
  SettingsSection,
  TYPE,
} from '../../../components/ui';
import { createRubric } from '../../../features/health/healthSlice';
import { SEGMENT_SCOPE_NOTE } from '../../../features/health/rubricText';
import type { RubricAppliesTo } from '../../../features/health/rubricTypes';
import { fetchSegments } from '../../../features/segments/segmentApi';
import type { SegmentListRow } from '../../../features/segments/segmentTypes';
import { useAppDispatch, useAppSelector } from '../../../hooks';

/**
 * A new scorecard for one record type: a name, a segment, a priority.
 *
 * Three fields rather than the whole editor. A scorecard is created and *then*
 * configured, because the components it starts with come from the server —
 * seeded with today's defaults so the editor opens on something that works
 * rather than an empty set the admin has to assemble before they can see what
 * any of it does.
 *
 * The segment picker carries FD-4's sentence above it. Binding a scorecard to
 * a segment is a tenant-wide statement — the backend evaluates the segment as
 * the workspace itself — and that consequence belongs on the screen where the
 * choice is made, not in a spec.
 */
export function NewRubricForm({
  appliesTo = 'organization',
  onClose,
  onCreated,
}: {
  appliesTo?: RubricAppliesTo;
  onClose: () => void;
  onCreated: () => void;
}) {
  const dispatch = useAppDispatch();
  const refusal = useAppSelector((state) => state.health.rubricError);
  const [name, setName] = useState('');
  const [segmentId, setSegmentId] = useState('');
  const [priority, setPriority] = useState('10');
  const [segments, setSegments] = useState<SegmentListRow[]>([]);
  const [saving, setSaving] = useState(false);
  const nameId = useId();
  const segmentFieldId = useId();
  const priorityId = useId();
  const errorId = useId();

  useEffect(() => {
    let live = true;
    // Read directly rather than through the store: this list is needed on one
    // form and nowhere else, so parking it in state would be state nobody
    // invalidates. A failure leaves the picker empty and the form still
    // usable for a default scorecard. Only segments of the scorecard's own
    // record type: the server refuses the other kind, since the id spaces
    // overlap and it would score the wrong rows.
    const kind = appliesTo === 'account' ? 'account' : 'customer';
    fetchSegments('all', '')
      .then((rows) => {
        if (live) setSegments(rows.filter((row) => row.kind === kind));
      })
      .catch(() => {
        if (live) setSegments([]);
      });
    return () => {
      live = false;
    };
  }, [appliesTo]);

  const trimmed = name.trim();
  const canSave = trimmed.length > 0 && !saving;

  const submit = async () => {
    if (!canSave) return;
    setSaving(true);
    const result = await dispatch(
      createRubric({
        name: trimmed,
        applies_to: appliesTo,
        segment: segmentId ? Number(segmentId) : null,
        ...(segmentId ? { priority: Number(priority) || 0 } : {}),
      }),
    );
    setSaving(false);
    // The server's refusal is already in the store and rendered below; only a
    // success closes the form, so a rejected name is still on screen to fix.
    if (createRubric.fulfilled.match(result)) onCreated();
  };

  return (
    <SettingsSection
      title="New scorecard"
      description="Create it, then choose what it measures."
      look="card"
      footer={
        <>
          <p className={`mr-auto ${TYPE.bodyMuted}`}>{saving ? 'Creating…' : ''}</p>
          <button type="button" onClick={onClose} className={BUTTON}>
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            aria-disabled={!canSave || undefined}
            aria-busy={saving || undefined}
            className={PRIMARY}
          >
            Create scorecard
          </button>
        </>
      }
    >
      <SettingsRow label="Name" htmlFor={nameId} error={refusal ?? undefined} errorId={errorId}>
        <input
          id={nameId}
          value={name}
          onChange={(event) => setName(event.target.value)}
          aria-invalid={refusal ? true : undefined}
          aria-describedby={refusal ? errorId : undefined}
          className={refusal ? `${INPUT} ${INVALID}` : INPUT}
          placeholder="Enterprise"
        />
      </SettingsRow>

      <SettingsRow
        label="Segment"
        htmlFor={segmentFieldId}
        hint={SEGMENT_SCOPE_NOTE}
        hintId={`${segmentFieldId}-hint`}
        stacked
      >
        <Select
          id={segmentFieldId}
          label="Segment"
          labelPosition="external"
          value={segmentId}
          onChange={setSegmentId}
          describedBy={`${segmentFieldId}-hint`}
          options={[
            { value: '', label: 'No segment — the workspace default' },
            ...segments.map((segment) => ({ value: String(segment.id), label: segment.name })),
          ]}
        />
      </SettingsRow>

      {segmentId ? (
        <SettingsRow
          label="Priority"
          htmlFor={priorityId}
          hint="Higher wins. No two segment scorecards can share a priority."
        >
          <input
            id={priorityId}
            type="number"
            min={0}
            value={priority}
            onChange={(event) => setPriority(event.target.value)}
            className={INPUT}
          />
        </SettingsRow>
      ) : null}

      {refusal ? (
        <p role="alert" className={`px-4 pb-3 ${FIELD_ERROR}`}>
          {refusal}
        </p>
      ) : null}
    </SettingsSection>
  );
}
