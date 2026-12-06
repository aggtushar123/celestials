// Slack message choices (2026-10-19; backend docs/API_CONTRACTS.md "Slack
// message choices"): a Slack message's bundle opens with "What should I do?".
// The words, and how the thread reads a choice. No em dash.
import type { BundleStep } from './bundleTypes';

export const CHOICE = {
  CHAT: 'Chat about this',
  /** The note the server gives every step of the track not chosen. */
  NOT_CHOSEN: 'Not chosen.',
  OPTIONS: 'What should I do?',
} as const;

export type ChoiceKey = 'task' | 'diagnose';

export function isChoice(step: BundleStep | null | undefined): boolean {
  return step?.kind === 'message.choose';
}

/** A step skipped because the other track was chosen: it stays out of the thread. */
export function notChosen(step: BundleStep): boolean {
  return step.status === 'skipped' && step.note === CHOICE.NOT_CHOSEN;
}

/** The words of the option chosen on an applied choice, for the reader's bubble. */
export function chosenLabel(step: BundleStep): string | null {
  const choose = step.preview.choose;
  if (!choose?.chosen) return null;
  return choose.options.find((option) => option.key === choose.chosen)?.label ?? null;
}

/** What the Ask pane is handed for a Slack message: who wrote it and its words. */
export function askDraft(sender: string, words: string): string {
  const said = words.trim();
  if (!said) return '';
  return sender ? `About ${sender}'s Slack message: "${said}" ` : `About this Slack message: "${said}" `;
}
