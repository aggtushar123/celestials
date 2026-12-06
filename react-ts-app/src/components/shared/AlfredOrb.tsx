import type { ReactNode } from 'react';
import { ThinkingOrb, type OrbState } from 'thinking-orbs';
import { canDrawOrb } from './orbStates';

/** What Alfred is doing right now, as a small moving orb beside the words
 *  that say it. Decorative: the words carry the meaning. It follows the
 *  app's light or dark and stands still under reduced motion (the library's
 *  own). Where the orb cannot be drawn, `fallback` shows instead. */
export function AlfredOrb({ doing, size = 20, fallback = null }: { doing: OrbState; size?: 20 | 32 | 64; fallback?: ReactNode }) {
  if (!canDrawOrb()) return <>{fallback}</>;
  return <ThinkingOrb state={doing} size={size} aria-hidden="true" role="presentation" data-part="orb" data-orb={doing} className="shrink-0" />;
}
