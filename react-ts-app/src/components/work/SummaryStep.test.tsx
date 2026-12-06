import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import { KIND_LABEL, SHORT_KIND_LABEL } from '../../features/agents/agentsText';
import type { Bundle } from '../../features/agents/bundleTypes';
import { GUIDED, SUMMARY, summaryHiddenFor } from '../../features/agents/guidedText';
import { B_ONE_PAGER, stubGuided } from '../../features/agents/testGuided';
import { orbForStep } from '../shared/orbStates';
import { renderWork } from '../../pages/work/testPages';
import { resetViewport } from '../../test/viewport';

// The summary step (owner, 2026-12-06): Faiz asks in Slack for Twilio's renewal
// summary; Alfred writes it and it goes into the Slack reply that follows.

const TEXT = 'Twilio: renewal summary\nTwilio’s health is 6.1 (average).\n\nRisks:\n• Seat use 68%';

const written = (text: string | null, inReply: boolean): Bundle => ({
  ...B_ONE_PAGER,
  id: 940,
  title: 'Twilio: renewal summary',
  status: 'done',
  next_step: null,
  can_stop: false,
  steps: [
    {
      ...B_ONE_PAGER.steps[0],
      id: 941,
      kind: 'record.summary',
      label: 'Write the summary',
      title: 'Write the renewal summary for Twilio',
      question: 'Should I write the renewal summary for Twilio?',
      status: 'applied',
      can_run: false,
      preview: { summary: { name: 'renewal summary', record: 'Twilio', text, written: true, in_reply: inReply } },
    },
  ],
});

const open = async (bundle: Bundle) => {
  stubGuided({ bundles: [bundle] });
  renderWork(`/work?queue=mine&bundle=${bundle.id}`);
  const panel = await screen.findByRole('dialog', { name: bundle.title });
  return within(panel).getByRole('list', { name: GUIDED.THREAD });
};

describe('the summary step', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });

  it('is named, and Alfred composes while it runs', () => {
    expect([KIND_LABEL['record.summary'], SHORT_KIND_LABEL['record.summary']]).toEqual(['Write the summary', 'Summary']);
    expect(orbForStep('record.summary')).toBe('composing');
  });

  it('shows the written summary and says it is in the reply', async () => {
    const thread = await open(written(TEXT, true));
    const bubble = thread.querySelector<HTMLElement>('[data-part="summary"]') as HTMLElement;
    expect(bubble).not.toBeNull();
    expect(bubble.textContent).toContain('Twilio: renewal summary');
    expect(bubble.textContent).toContain('Seat use 68%');
    expect(within(bubble).getByText(SUMMARY.IN_REPLY)).toBeInTheDocument();
  });

  it('says nothing about the reply when it did not go there', async () => {
    const thread = await open(written(TEXT, false));
    expect(within(thread).queryByText(SUMMARY.IN_REPLY)).not.toBeInTheDocument();
  });

  it('keeps the text from anyone but its runner', async () => {
    const thread = await open(written(null, true));
    const bubble = thread.querySelector<HTMLElement>('[data-part="summary"]') as HTMLElement;
    expect(within(bubble).getByText(summaryHiddenFor(B_ONE_PAGER.run_by?.name ?? 'its runner'))).toBeInTheDocument();
    expect(within(thread).queryByText(SUMMARY.IN_REPLY)).not.toBeInTheDocument();
  });
});
