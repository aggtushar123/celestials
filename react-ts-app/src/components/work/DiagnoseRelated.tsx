import { useId } from 'react';
import { Hash, Mail, Phone, StickyNote, Ticket, Users, type LucideIcon } from 'lucide-react';
import type { DiagnoseRelated as Related, RelatedKind } from '../../features/agents/agentTypes';
import { DIAGNOSE, relatedGroups, shortDate } from '../../features/agents/diagnoseText';
import { Badge, TYPE } from '../ui';
import { SourceLink } from './GuidedParts';

const ICON: Record<RelatedKind, LucideIcon> = { ticket: Ticket, slack: Hash, call: Phone, email: Mail, note: StickyNote, contribution: Users };

/** The diagnosis's related items (guided diagnose demo D1, decision 2 and 3):
 *  four groups, each a labelled list, inside the agent's bubble. */
export function DiagnoseRelated({ related }: { related: Related }) {
  const base = useId();
  const groups = relatedGroups(related);
  if (groups.length === 0) return null;
  return (
    <div data-part="related" className="flex flex-col gap-3">
      {groups.map((group) => {
        const id = `${base}-${group.key}`;
        return (
          <section key={group.key} className="flex flex-col gap-1">
            <p id={id} className={TYPE.label}>
              {group.title}
            </p>
            <ul aria-labelledby={id} className="flex flex-col gap-1">
              {group.items.map((item) => {
                const Icon = ICON[item.kind];
                return (
                  <li key={`${item.kind}-${item.id}`} className="flex min-w-0 items-start gap-2">
                    <Icon className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
                    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                      <span className={`${TYPE.meta} min-w-0 break-words`}>
                        <SourceLink url={item.url} label={item.label} />
                        {item.at ? ` · ${shortDate(item.at)}` : ''}
                      </span>
                      {item.named ? <Badge>{DIAGNOSE.NAMED}</Badge> : null}
                      {item.unanswered ? <Badge tone="warning">{DIAGNOSE.NO_REPLY}</Badge> : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
