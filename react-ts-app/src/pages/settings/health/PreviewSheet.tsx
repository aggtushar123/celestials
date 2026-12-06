import { useState } from 'react';
import { INPUT, LoadingState, NUM, PRIMARY, Sheet, TD, TD_NUM, TABLE, TH, TYPE } from '../../../components/ui';
import { HEALTH_COLORS } from '../../../features/customers/formatters';
import {
  PREVIEW_AFTER_LABEL,
  PREVIEW_NOW_LABEL,
  hiddenMoversSentence,
  overriddenSentence,
  unscorableSentence,
} from '../../../features/health/rubricText';
import type { BandCounts, HealthBand, PreviewResponse } from '../../../features/health/rubricTypes';

const BANDS: HealthBand[] = ['good', 'average', 'poor'];
const BAND_LABELS: Record<HealthBand, string> = { good: 'Good', average: 'Average', poor: 'Poor' };

/**
 * What publishing would do to the book, before it does it.
 *
 * The UI half of HR-17: an admin who cannot see the consequence of moving
 * Customer Touch from 4.0 to 2.0 is guessing, and a guess applied to every
 * renewal conversation in the company is worse than no feature at all. So
 * Publish lives here, at the end of the evidence, rather than beside the
 * weights where it could be pressed without reading any.
 *
 * **FD-6 could not be followed and this is the correction.** It said to reuse
 * `pages/health/HealthDistribution.tsx` for the two distributions. That
 * component is a whole page: it fetches the entire customer book itself,
 * takes no props, and renders live figures. Two of them here would fire two
 * book-wide fetches inside a drawer and then show *current* health rather
 * than the preview's before and after — the one thing this panel exists to
 * compare. The distributions are three counts each, already in the response,
 * so they are drawn here as a bar.
 */
export function PreviewSheet({
  recordNoun = 'Organization',
  preview,
  loading,
  error,
  busy,
  canPublish,
  publishHint,
  onPublish,
  onClose,
}: {
  /** What the movers table's first column is headed: the scorecard's record type. */
  recordNoun?: string;
  preview: PreviewResponse | null;
  loading: boolean;
  error: string | null;
  busy: boolean;
  canPublish: boolean;
  publishHint: string;
  onPublish: (note: string) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState('');

  return (
    <Sheet
      title="Preview changes"
      description="Nothing here is saved to a score until you publish."
      busy={busy}
      onClose={onClose}
      footer={
        <>
          <p className={`mr-auto ${TYPE.bodyMuted}`} role="status">
            {busy ? 'Publishing…' : publishHint}
          </p>
          {/* No second Close here: the sheet has its own X, Escape and the
              scrim. A fourth way out, sharing a name with one of them, is two
              controls called "Close" in one dialog. */}
          <button
            type="button"
            // Guarded, not just aria-disabled: the attribute keeps focus on
            // the button after a publish (a disabled one drops it to the
            // page), so it has to refuse the press itself.
            onClick={() => {
              if (canPublish && !busy) onPublish(note);
            }}
            aria-disabled={!canPublish || busy || undefined}
            aria-busy={busy || undefined}
            className={PRIMARY}
          >
            Publish
          </button>
        </>
      }
    >
      <div className="flex flex-col gap-6 p-4">
        {loading ? (
          <LoadingState label="Working out what would change…" variant="block" />
        ) : error ? (
          // A failed preview leaves Publish disabled (the gate reads the
          // store, which cleared the evidence), so this only has to say why.
          <p role="alert" className={TYPE.body}>
            {error}
          </p>
        ) : preview ? (
          <PreviewBody recordNoun={recordNoun} preview={preview} note={note} onNote={setNote} />
        ) : null}
      </div>
    </Sheet>
  );
}

function PreviewBody({
  recordNoun,
  preview,
  note,
  onNote,
}: {
  recordNoun: string;
  preview: PreviewResponse;
  note: string;
  onNote: (next: string) => void;
}) {
  const exclusions = [
    overriddenSentence(preview.overridden_excluded),
    unscorableSentence(preview.unscorable),
    hiddenMoversSentence(preview.movers_hidden),
  ].filter(Boolean) as string[];

  return (
    <>
      <section className="flex flex-col gap-3">
        <h3 className={TYPE.label}>Where the book sits</h3>
        <BandBar label={PREVIEW_NOW_LABEL} counts={preview.distribution.before} />
        <BandBar label={PREVIEW_AFTER_LABEL} counts={preview.distribution.after} />
      </section>

      <section className="flex flex-col gap-2">
        <h3 className={TYPE.label}>What moves</h3>
        <p className={TYPE.body}>
          <span className={NUM}>{preview.moved.up}</span> up,{' '}
          <span className={NUM}>{preview.moved.down}</span> down,{' '}
          <span className={NUM}>{preview.moved.unchanged}</span> unchanged, of{' '}
          <span className={NUM}>{preview.scored}</span> scored.
        </p>
        {/* FD-7: the exclusions in plain words, not a footnote. */}
        {exclusions.map((sentence) => (
          <p key={sentence} className={TYPE.bodyMuted}>
            {sentence}
          </p>
        ))}
      </section>

      {preview.movers.length > 0 ? (
        <section className="flex flex-col gap-2">
          <h3 className={TYPE.label}>Biggest movers</h3>
          <table className={TABLE}>
            <thead>
              <tr>
                <th className={TH} scope="col">
                  {recordNoun}
                </th>
                <th className={`${TH} text-right`} scope="col">
                  Before
                </th>
                <th className={`${TH} text-right`} scope="col">
                  After
                </th>
                <th className={`${TH} text-right`} scope="col">
                  Change
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {preview.movers.map((mover) => (
                <tr key={mover.id}>
                  <td className={TD}>
                    <span className="block truncate">{mover.name}</span>
                    {mover.before_band !== mover.after_band ? (
                      <span className={TYPE.meta}>
                        {BAND_LABELS[mover.before_band]} → {BAND_LABELS[mover.after_band]}
                      </span>
                    ) : null}
                  </td>
                  <td className={TD_NUM}>{mover.before}</td>
                  <td className={TD_NUM}>{mover.after}</td>
                  <td className={TD_NUM}>{mover.change}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}

      <section className="flex flex-col gap-1">
        <label htmlFor="publish-note" className={TYPE.label}>
          Note (optional)
        </label>
        <input
          id="publish-note"
          value={note}
          maxLength={500}
          onChange={(event) => onNote(event.target.value)}
          placeholder="Why this changed"
          className={INPUT}
        />
        <p className={TYPE.meta}>Read in the version history when someone asks why the book moved.</p>
      </section>
    </>
  );
}

/**
 * Three counts as one bar. Labelled directly rather than by a legend, and
 * with the numbers written out, so it never carries meaning by colour alone.
 */
function BandBar({ label, counts }: { label: string; counts: BandCounts }) {
  const total = BANDS.reduce((sum, band) => sum + counts[band], 0);
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between gap-3">
        <p className={TYPE.label}>{label}</p>
        <p className={`${TYPE.meta} ${NUM}`}>
          {BANDS.map((band) => `${BAND_LABELS[band]} ${counts[band]}`).join(' · ')}
        </p>
      </div>
      <div className="flex h-2 overflow-hidden rounded-full bg-subtle" role="presentation">
        {BANDS.map((band) =>
          counts[band] > 0 ? (
            <span
              key={band}
              className={HEALTH_COLORS[band]}
              style={{ width: `${total ? (counts[band] / total) * 100 : 0}%` }}
            />
          ) : null,
        )}
      </div>
    </div>
  );
}
