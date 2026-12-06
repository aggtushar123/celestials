// Portfolio review deck (2026-10-18; backend docs/API_CONTRACTS.md
// "report.portfolio"): the words of the guided brief, and its .pptx download.
// The deck is served with the session's bearer token, so it is fetched into a
// blob and saved. No em dash.
import { apiFetchBlob } from '../../lib/apiClient';
import { saveUrl } from '../mail/mailAttachments';
import type { PortfolioDeckPreview, PortfolioReason } from './agentTypes';

export const PORTFOLIO = {
  READY: 'Here is the deck for your review.',
  HEALTH_FELL: 'Health fell',
  RENEWALS: 'Renewals in 90 days',
  AT_RISK: 'Renewals at risk',
  NOT_GOOD: 'Not in good health',
  WON_LOST: 'Won / lost',
  ATTENTION: 'Accounts that need attention',
  RENEWALS_LIST: 'Renewals due next',
  NONE: 'None in this period.',
  DOWNLOAD: 'Download deck (.pptx)',
  DOWNLOADING: 'Downloading…',
  DOWNLOAD_FAILED: "Couldn't get the deck. Try again.",
  ACTIONS: 'Deck actions',
} as const;

const counted = (n: number, word: string, plural = `${word}s`) => `${n} ${n === 1 ? word : plural}`;

/** "Reads 10 accounts, 5 renewals and 7 renewal or expansion outcomes." */
export const portfolioReadsText = (c: PortfolioDeckPreview['counts']): string => `Reads ${counted(c.accounts, 'account')}, ${counted(c.renewals, 'renewal')} and ${counted(c.outcomes, 'renewal or expansion outcome')}.`;

export const improvedText = (n: number): string => `${n} improved`;
export const renewsInText = (days: number): string => (days === 0 ? 'Renews today' : days === 1 ? 'Renews tomorrow' : `Renews in ${days} days`);
export const healthText = (score: string): string => `Health ${score}`;

/** "Critical ticket open since 9 Oct: SSO login failures (TKT-4821)". */
export const reasonText = (reason: PortfolioReason): string => (reason.source.label ? `${reason.text} (${reason.source.label})` : reason.text);

/** The saved file's name, the backend's own: "portfolio-health-renewals-brief-2026-10-18.pptx". */
export const deckFilename = (day: string): string => `portfolio-health-renewals-brief-${day}.pptx`;

const PPTX = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';

/** Download: fetched with the session, saved under its file name. */
export async function downloadPortfolioDeck(downloadUrl: string, day: string): Promise<void> {
  const blob = await apiFetchBlob(downloadUrl);
  const url = URL.createObjectURL(new Blob([blob], { type: PPTX }));
  try {
    saveUrl(url, deckFilename(day));
  } finally {
    URL.revokeObjectURL(url);
  }
}
