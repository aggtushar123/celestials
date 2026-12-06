import { useEffect, useRef, useState } from 'react';
import { Building2, ListTodo, Plus, X } from 'lucide-react';
import { CopilotRail } from '../copilot/CopilotRail';
import type { Conversation } from '../../pages/copilot/types';
import { trapTab } from '../../lib/focusTrap';
import { QuickAdd } from './QuickAdd';
import { RailCard } from '../copilot/RailCard';
import { ScheduledCard } from './ScheduledCard';
import { todoAdded } from './taskChanges';
import { clearAskRequest, useAskRequest } from './askAbout';

const ASK = 'Ask Alfred';
const CLOSE = 'Close Ask Alfred';

/** Work's right pane from lg (owner, 2026-10-16): Scheduled (the reader's
 *  dated to-dos and tasks) and Add a to-do, both in the Next event template,
 *  then Ask Alfred in the rest, about Work. A to-do added here lands in
 *  My work through `todoAdded`, as if the list's own box had added it.
 *  Slack message choices (2026-10-19): "Chat about this" (`askAbout`) opens
 *  it with the message ready to send and the record as its context. */
export function WorkAskPane() {
  const ask = useAsk();
  return (
    <CopilotRail
      label={ASK}
      className="w-[320px]"
      top={
        <div data-part="work-pane" className="flex max-h-[60%] min-h-0 shrink-0 flex-col gap-3 overflow-y-auto custom-scrollbar">
          <ScheduledCard />
          <RailCard title="Add a to-do" icon={Plus}>
            <QuickAdd onAdded={todoAdded} bare />
          </RailCard>
        </div>
      }
      {...ask}
    />
  );
}

/** Below lg there is no pane: "Chat about this" opens Ask Alfred as a
 *  full-screen sheet; focus moves in, Tab is trapped, Escape or Close ends it. */
export function WorkAskSheet() {
  const request = useAskRequest();
  const ask = useAsk();
  const sheetRef = useRef<HTMLDivElement>(null);
  const open = request !== null;
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      const root = sheetRef.current;
      if (!root) return;
      if (event.key === 'Escape') clearAskRequest();
      if (event.key === 'Tab') trapTab(event, root);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);
  if (!open) return null;
  return (
    <div ref={sheetRef} role="dialog" aria-modal="true" aria-label={ASK} className="animate-slide-in-right fixed inset-0 z-50 flex flex-col bg-surface">
      <div className="flex justify-end p-2">
        <button
          type="button"
          onClick={clearAskRequest}
          aria-label={CLOSE}
          title="Close"
          className="flex h-11 w-11 items-center justify-center rounded-lg text-ink-muted hover:bg-subtle hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
        >
          <X className="h-[18px] w-[18px]" aria-hidden="true" />
        </button>
      </div>
      <CopilotRail label={ASK} variant="plain" className="w-full flex-1 !rounded-none !border-0" {...ask} />
    </div>
  );
}

/** The rail's conversation, context and draft: the record a request is
 *  about (else Work), each removable, and the request's text in the composer. */
function useAsk() {
  const request = useAskRequest();
  const [conversation, setConversation] = useState<Conversation | null>(null);
  // Which context was removed: Work (0) or a request's record (its nonce).
  const [cleared, setCleared] = useState<number | null>(null);
  const key = request?.about ? request.nonce : 0;
  const context = cleared === key
    ? null
    : request?.about
      ? { kind: 'label' as const, label: request.about, icon: <Building2 className="h-3.5 w-3.5" aria-hidden="true" /> }
      : { kind: 'label' as const, label: 'Work', icon: <ListTodo className="h-3.5 w-3.5" aria-hidden="true" /> };
  return {
    context,
    onClearContext: () => setCleared(key),
    conversation,
    onConversation: setConversation,
    draft: request ? { text: request.text, nonce: request.nonce } : null,
  };
}
