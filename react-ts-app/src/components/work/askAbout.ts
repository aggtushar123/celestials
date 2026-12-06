import { useSyncExternalStore } from 'react';

/** What the Work Ask pane is asked to open with (Slack message choices,
 *  2026-10-19, "Chat about this"): a draft for its composer and the record
 *  it is about, as its context. `nonce` tells one request from the next. */
export interface AskRequest {
  text: string;
  about: string | null;
  nonce: number;
}

const target = new EventTarget();
let current: AskRequest | null = null;
let count = 0;

/** Opens the Ask pane (a sheet below lg) with `text` ready to send. */
export function askAbout(text: string, about: string | null): void {
  count += 1;
  current = { text, about, nonce: count };
  target.dispatchEvent(new Event('change'));
}

/** The request is used up (the pane or sheet closed). */
export function clearAskRequest(): void {
  if (current === null) return;
  current = null;
  target.dispatchEvent(new Event('change'));
}

function subscribe(onChange: () => void): () => void {
  target.addEventListener('change', onChange);
  return () => target.removeEventListener('change', onChange);
}

export function useAskRequest(): AskRequest | null {
  return useSyncExternalStore(subscribe, () => current, () => null);
}
