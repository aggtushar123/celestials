import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { KIND_LABEL, SHORT_KIND_LABEL, previewText } from '../../features/agents/agentsText';
import { stepAsAction } from '../../features/agents/bundleText';
import { GUIDED } from '../../features/agents/guidedText';
import { ONE_PAGER as WORDS, healthValue, onePagerFilename, onePagerReadsText, renewalValue } from '../../features/agents/onePager';
import { B_ONE_PAGER, ONE_PAGER, ONE_PAGER_BEFORE, ONE_PAGER_DOWNLOAD, stepRuns, stubGuided } from '../../features/agents/testGuided';
import { prepText } from '../../features/calendar/meetingText';
import { renderWork } from '../../pages/work/testPages';
import { resetViewport } from '../../test/viewport';

// Meeting one pager (owner, 2026-10-19): Jesh's meeting asks Faiz, a guest, for
// a one pager on Twilio; Faiz prepares it with review and run.

const open = async () => {
  renderWork(`/work?queue=mine&bundle=${B_ONE_PAGER.id}`);
  return screen.findByRole('dialog', { name: B_ONE_PAGER.title });
};
const thread = (panel: HTMLElement) => within(panel).getByRole('list', { name: GUIDED.THREAD });
const page = (panel: HTMLElement) => panel.querySelector<HTMLElement>('[data-part="one-pager"]') as HTMLElement;
const fetches = (spy: ReturnType<typeof vi.fn>) => spy.mock.calls.filter(([url]) => new URL(String(url)).pathname === ONE_PAGER_DOWNLOAD);

describe('one pager text', () => {
  it('names the kind and words its preview, figures and file', () => {
    expect([KIND_LABEL['report.onepager'], SHORT_KIND_LABEL['report.onepager']]).toEqual(['Prepare the one pager', 'One pager']);
    expect(previewText(stepAsAction(B_ONE_PAGER, B_ONE_PAGER.steps[0]))).toBe('Prepare the one pager on Twilio for Twilio QBR');
    expect(onePagerReadsText(ONE_PAGER_BEFORE)).toBe("Reads Twilio's health, 2 open tickets and 1 open deal.");
    expect([healthValue(ONE_PAGER), renewalValue(ONE_PAGER)]).toEqual(['6.1 (from 7.8)', '28 Nov (40 days)']);
    expect(onePagerFilename(ONE_PAGER)).toBe('twilio-one-pager-2026-10-19.pptx');
    expect([prepText({ kind: 'report.onepager', status: 'proposed', bundle_id: 1 }), prepText({ kind: 'report.onepager', status: 'applied', bundle_id: 1 })]).toEqual(['Prepare the one pager', 'Open the one pager']);
  });
});

describe('one pager in the guided conversation', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });

  it('asks who asked and what it reads, then Yes shows the page and its download', async () => {
    const { spy } = stubGuided({ bundles: [B_ONE_PAGER] });
    const panel = await open();
    expect(within(thread(panel)).getByText('Jesh asked you to prepare for Twilio QBR tomorrow at 10:00. Should I prepare the one pager on Twilio?')).toBeInTheDocument();
    expect(within(thread(panel)).getByText("Reads Twilio's health, 2 open tickets and 1 open deal.")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole('button', { name: GUIDED.YES }));
    await within(thread(panel)).findByText(WORDS.READY);
    expect(stepRuns(spy).map((r) => r.step)).toEqual([921]);
    const card = page(panel);
    expect(within(card).getByRole('heading', { name: 'Twilio: one pager' })).toBeInTheDocument();
    for (const said of ['6.1 (from 7.8)', '28 Nov (40 days)', '410 of 600', 'Confirm the renewal due on 28 Nov (40 days away).', 'TW-4101 (Critical, 2 days): EU verification texts arriving late', 'Seat use 68% (410 of 600 seats) (Licence utilisation)']) {
      expect(within(card).getByText(said)).toBeInTheDocument();
    }
    expect(within(card).getByText(/^Twilio EU expansion: Negotiation, .*6,500.* MRR$/)).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: WORDS.DOWNLOAD })).toBeInTheDocument();
  });

  it('Download fetches the one pager with the session and saves it as .pptx', async () => {
    const { spy } = stubGuided({ bundles: [B_ONE_PAGER] });
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:page'), revokeObjectURL: vi.fn() }));
    const saved: { href: string; download: string }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      saved.push({ href: this.href, download: this.download });
    });
    const panel = await open();
    await userEvent.click(within(panel).getByRole('button', { name: GUIDED.YES }));
    await within(thread(panel)).findByText(WORDS.READY);
    await userEvent.click(within(page(panel)).getByRole('button', { name: WORDS.DOWNLOAD }));
    await waitFor(() => expect(saved).toEqual([{ href: 'blob:page', download: 'twilio-one-pager-2026-10-19.pptx' }]));
    expect(fetches(spy)).toHaveLength(1);
  });
});
