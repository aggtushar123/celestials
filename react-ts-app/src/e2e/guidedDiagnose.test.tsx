import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DIAGNOSE } from '../features/agents/diagnoseText';
import { GUIDED } from '../features/agents/guidedText';
import { B_TICKET_LED, stubGuided } from '../features/agents/testGuided';
import { renderWork } from '../pages/work/testPages';
import { resetViewport, setViewport } from '../test/viewport';

// End-to-end tier (jsdom): the real router, pages and store; only fetch is
// stubbed, in the guided diagnose D1 contract's shapes. Fake people; nothing
// is sent. No em dash.

afterEach(() => {
  vi.unstubAllGlobals();
  resetViewport();
  document.body.style.overflow = '';
});

describe('Guided diagnose demo D1, end to end', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('on a phone: the ticket-led request is asked, diagnosed and explained', { timeout: 60000 }, async () => {
    setViewport(390);
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_TICKET_LED.id}`);
    const panel = await screen.findByRole('dialog', { name: 'Twilio: EU verification texts arriving late (TW-4101)' });
    expect(within(panel).getByText('Should I diagnose?')).toBeInTheDocument();
    expect(within(panel).getByText("Twilio's health dropped from 7.8 to 6.1.")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole('button', { name: GUIDED.YES }));
    expect(await within(panel).findByText(DIAGNOSE.FINDINGS)).toBeInTheDocument();
    for (const name of ['Related Jira issues', 'Related conversations', 'Related emails', 'What I found']) {
      expect(within(panel).getByRole('list', { name })).toBeInTheDocument();
    }
    expect(within(panel).getByText('Named in the message')).toBeInTheDocument();
    expect(within(panel).getByText('No reply yet')).toBeInTheDocument();
  });
});
