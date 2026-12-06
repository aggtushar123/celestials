import { useId } from 'react';
import type { DiagnoseFacts as Facts } from '../../features/agents/agentTypes';
import { DIAGNOSE, factLines } from '../../features/agents/diagnoseText';
import { TYPE } from '../ui';
import { SourceLink } from './GuidedParts';

/** What the diagnosis found (guided diagnose demo D1, decision 4): the
 *  server's checked facts, one line each, in its words. */
export function DiagnoseFacts({ facts, record }: { facts: Facts; record: string }) {
  const id = useId();
  const lines = factLines(facts, record);
  if (lines.length === 0) return null;
  return (
    <section data-part="facts" className="flex flex-col gap-1">
      <p id={id} className={TYPE.label}>
        {DIAGNOSE.FOUND}
      </p>
      <ul aria-labelledby={id} className="flex list-disc flex-col gap-1 pl-5">
        {lines.map((line) => (
          <li key={line.key} data-fact={line.key} className="break-words">
            {line.text}
            {line.link ? (
              <>
                {' '}
                <SourceLink url={line.link.url} label={line.link.label} />
              </>
            ) : null}
            {line.muted ? <span className={`block ${TYPE.meta}`}>{line.muted}</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
