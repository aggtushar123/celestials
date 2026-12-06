// Meeting one pager (2026-10-19; backend docs/API_CONTRACTS.md "Meeting preps
// for a named guest, and the customer one pager"): the words of the guided
// one pager, and its .pptx download, fetched with the session. No em dash.
import { apiFetchBlob } from '../../lib/apiClient';
import { saveUrl } from '../mail/mailAttachments';
import type { OnePager, OnePagerPreview } from './agentTypes';
import { reportMoney } from './salesReport';

export const ONE_PAGER = {
  READY: 'Here is the one pager.',
  HEALTH: 'Health',
  ARR: 'ARR',
  RENEWAL: 'Renewal',
  SEATS: 'Seats in use',
  TALKING_POINTS: 'Talking points',
  TICKETS: 'Open tickets',
  DEALS: 'Deals',
  RISKS: 'Risks',
  NO_TICKETS: 'No open High or Critical tickets.',
  NO_DEALS: 'No open or recent deals.',
  NO_RISKS: 'No risks found.',
  NONE: 'None on record',
  DOWNLOAD: 'Download one pager (.pptx)',
  DOWNLOADING: 'Downloading…',
  DOWNLOAD_FAILED: "Couldn't get the one pager. Try again.",
  ACTIONS: 'One pager actions',
} as const;

const counted = (n: number, word: string) => `${n} ${n === 1 ? word : `${word}s`}`;

/** "Reads Twilio's health, 2 open tickets and 1 open deal." */
export const onePagerReadsText = (p: OnePagerPreview): string => `Reads ${p.record}'s health, ${counted(p.counts.tickets, 'open ticket')} and ${counted(p.counts.deals, 'open deal')}.`;

export const pageTitle = (page: OnePager): string => `${page.record.name}: one pager`;

/** "6.1 (from 7.8)" when it moved, else the score, else "-". */
export function healthValue(page: OnePager): string {
  const h = page.health;
  if (!h?.score) return '-';
  return h.from && h.direction !== 'flat' ? `${h.score} (from ${h.from})` : h.score;
}

export const renewalValue = (page: OnePager): string => (page.renewal ? `${page.renewal.label} (${page.renewal.days} days)` : ONE_PAGER.NONE);
export const seatsValue = (page: OnePager): string => (page.seats?.contracted ? `${page.seats.active ?? 0} of ${page.seats.contracted}` : '-');
export const arrValue = (page: OnePager): string => (page.arr ? reportMoney(page.arr, page.currency) : '-');

export const ticketText = (t: NonNullable<OnePager['tickets']>[number]): string =>
  `${t.number || 'Ticket'} (${t.priority}${t.days_open !== null ? `, ${counted(t.days_open, 'day')}` : ''}): ${t.title}`;
export const dealText = (d: NonNullable<OnePager['deals']>[number], currency: string): string => `${d.title}: ${d.stage}${d.mrr ? `, ${reportMoney(d.mrr, currency)} MRR` : ''}`;
export const closedText = (d: NonNullable<OnePager['closed']>[number]): string => `${d.result === 'won' ? 'Won' : 'Lost'} ${d.title}`;

/** The saved file's name, like the backend's: "twilio-one-pager-2026-10-19.pptx". */
export function onePagerFilename(page: OnePager): string {
  const slug = page.record.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'customer';
  return `${slug}-one-pager-${page.generated_at.slice(0, 10)}.pptx`;
}

const PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';

export async function downloadOnePager(downloadUrl: string, page: OnePager): Promise<void> {
  const blob = await apiFetchBlob(downloadUrl);
  const url = URL.createObjectURL(new Blob([blob], { type: PPTX }));
  try {
    saveUrl(url, onePagerFilename(page));
  } finally {
    URL.revokeObjectURL(url);
  }
}
