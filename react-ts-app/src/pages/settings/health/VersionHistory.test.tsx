import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import healthReducer, { initialHealthState } from '../../../features/health/healthSlice';
import type {
  RubricComponentRow,
  RubricVersionDetail,
  WhenMissing,
} from '../../../features/health/rubricTypes';
import { VersionHistory } from './VersionHistory';

/**
 * The history, and the diff it computes rather than stores.
 *
 * Each kind of change gets its own test because they are named apart on
 * purpose: "support tickets changed" does not say whether somebody switched
 * it on, off, or doubled its weight, and a year later that is the question.
 */

const component = (
  key: string,
  weight: string,
  when_missing: WhenMissing = 'exclude',
  settings: Record<string, number> = {},
): RubricComponentRow => ({
  key,
  label: key === 'ai_pulse' ? 'AI Pulse' : key,
  enabled: true,
  weight,
  share: 100,
  when_missing,
  settings,
  position: 0,
});

const version = (
  number: number,
  components: RubricComponentRow[],
  over: Partial<RubricVersionDetail> = {},
): RubricVersionDetail => ({
  number,
  published_at: '2026-10-27T09:00:00Z',
  published_by: 'Alice Admin',
  note: '',
  bands: { good_min: '7.0', average_min: '4.0' },
  components,
  ...over,
});

function renderHistory(versions: RubricVersionDetail[] | undefined) {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(JSON.stringify({ count: versions?.length ?? 0, results: versions ?? [] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }),
  );
  const store = configureStore({
    reducer: { health: healthReducer },
    preloadedState: {
      health: {
        ...initialHealthState,
        versions: (versions ? { 7: versions } : {}) as Record<number, RubricVersionDetail[]>,
      },
    },
  });
  render(
    <Provider store={store}>
      <VersionHistory rubricId={7} />
    </Provider>,
  );
}

const entryFor = (number: number) =>
  screen.getByText((_, element) => element?.textContent?.trim() === `Version ${number}`).closest('li') as HTMLElement;

describe('VersionHistory', () => {
  it('reads newest first', async () => {
    renderHistory([version(3, [component('a', '1')]), version(2, [component('a', '1')]), version(1, [component('a', '1')])]);
    // Matched on the element, not the default text matcher: the number sits
    // in a `tabular-nums` span, and Testing Library's matcher joins only an
    // element's *direct* text children — so `<p>Version <span>3</span></p>`
    // reads as "Version". A row's own textContent is no good either: it runs
    // "Version 3" into "27 Oct 2026" with no separator.
    const numbers = (
      await screen.findAllByText(
        (_content, element) =>
          element?.tagName === 'P' && /^Version \d+$/.test(element.textContent?.trim() ?? ''),
      )
    ).map((label) => label.textContent?.replace('Version ', ''));
    expect(numbers).toEqual(['3', '2', '1']);
  });

  it('names who published, and when', () => {
    renderHistory([version(1, [component('a', '1')])]);
    expect(screen.getByText('27 Oct 2026 · Alice Admin')).toBeInTheDocument();
  });

  it('formats the date rather than printing NaN from a timestamp', () => {
    // `formatDate` splits on dashes and takes a date, not a timestamp; handed
    // the whole thing it reads "NaN Oct 2026".
    renderHistory([version(1, [component('a', '1')])]);
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();
  });

  it('names Alfred for the scorecard nobody chose', () => {
    renderHistory([version(1, [component('a', '1')], { published_by: null })]);
    expect(screen.getByText(/· Alfred$/)).toBeInTheDocument();
  });

  it('shows a note when there is one', () => {
    renderHistory([version(1, [component('a', '1')], { note: 'Seats are what enterprise health means' })]);
    expect(screen.getByText('Seats are what enterprise health means')).toBeInTheDocument();
  });

  it('renders nothing at all for an empty note, rather than "No note"', () => {
    // A line saying somebody declined to explain themselves is noise.
    renderHistory([version(1, [component('a', '1')], { note: '' })]);
    expect(screen.queryByText(/no note/i)).not.toBeInTheDocument();
  });

  it('shows no diff for version 1: there is nothing to compare it against', () => {
    renderHistory([version(1, [component('a', '1')])]);
    expect(screen.queryByLabelText('What version 1 changed')).not.toBeInTheDocument();
    expect(screen.queryByText(/No component changed/)).not.toBeInTheDocument();
  });

  it('names an added component', () => {
    renderHistory([
      version(2, [component('a', '1'), component('ai_pulse', '2')]),
      version(1, [component('a', '1')]),
    ]);
    expect(within(entryFor(2)).getByText('Added: AI Pulse')).toBeInTheDocument();
  });

  it('names a removed component', () => {
    renderHistory([
      version(2, [component('a', '1')]),
      version(1, [component('a', '1'), component('ai_pulse', '2')]),
    ]);
    expect(within(entryFor(2)).getByText('Removed: AI Pulse')).toBeInTheDocument();
  });

  it('names a re-weight', () => {
    renderHistory([version(2, [component('ai_pulse', '5')]), version(1, [component('ai_pulse', '2')])]);
    expect(within(entryFor(2)).getByText('Re-weighted: AI Pulse')).toBeInTheDocument();
  });

  it('names a moved threshold apart from a re-weight', () => {
    renderHistory([
      version(2, [component('ai_pulse', '2', 'exclude', { horizon_days: 30 })]),
      version(1, [component('ai_pulse', '2', 'exclude', { horizon_days: 90 })]),
    ]);
    const entry = within(entryFor(2));
    expect(entry.getByText('Threshold changed: AI Pulse')).toBeInTheDocument();
    expect(entry.queryByText('Re-weighted: AI Pulse')).not.toBeInTheDocument();
  });

  it('names a changed missing-data rule apart again', () => {
    renderHistory([
      version(2, [component('ai_pulse', '2', 'zero')]),
      version(1, [component('ai_pulse', '2', 'exclude')]),
    ]);
    expect(within(entryFor(2)).getByText('Missing-data rule changed: AI Pulse')).toBeInTheDocument();
  });

  it('says so when only the bands moved, rather than looking like a publish that did nothing', () => {
    renderHistory([
      version(2, [component('ai_pulse', '2')], { bands: { good_min: '8.0', average_min: '4.0' } }),
      version(1, [component('ai_pulse', '2')]),
    ]);
    expect(within(entryFor(2)).getByText('No component changed — only the bands.')).toBeInTheDocument();
  });

  it('shows each version its own bands', () => {
    renderHistory([version(1, [component('a', '1')], { bands: { good_min: '8.5', average_min: '5.0' } })]);
    expect(screen.getByText('Good 8.5 · Average 5.0')).toBeInTheDocument();
  });

  it('explains a draft rather than showing an empty card', async () => {
    renderHistory([]);
    expect(await screen.findByText('Nothing published yet')).toBeInTheDocument();
    expect(screen.getByText(/not scoring anything/)).toBeInTheDocument();
  });

  it('shows a loading state before the history arrives', () => {
    renderHistory(undefined);
    expect(screen.getByText('Loading the history…')).toBeInTheDocument();
  });
});
