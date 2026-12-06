import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Mic, Sparkles } from 'lucide-react';
import type { VoiceState } from '../../features/voice/useVoice';
import { PHASE, VOICE } from '../../features/voice/voiceText';
import { BUTTON, Badge, Banner, Card, CardBody, CardHeader, INPUT, TYPE } from '../ui';
import { AlfredOrb } from '../shared/AlfredOrb';

const ALFRED_LINE = `min-w-0 max-w-[85%] rounded-xl rounded-tl-sm bg-subtle px-3 py-2 ${TYPE.body}`;
const YOUR_LINE = 'ml-auto max-w-[85%] rounded-xl rounded-tr-sm bg-accent px-3 py-2 text-[13px] leading-5 font-semibold text-on-accent';

/** What Alfred is doing now, said to a screen reader as it changes. */
function Status({ state }: { state: VoiceState }) {
  const live = state.phase === 'listening' || state.phase === 'speaking';
  const words = state.phase === 'working' ? state.working || PHASE.working : PHASE[state.phase];
  // While Alfred is looking something up or the call is opening, his orb stands in for the microphone.
  const busy = state.phase === 'working' || state.phase === 'connecting';
  const mic = (
    <span aria-hidden="true" className={`inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${live ? 'bg-accent text-on-accent' : 'bg-subtle text-ink-muted'}`}>
      <Mic className="h-3.5 w-3.5" aria-hidden="true" />
    </span>
  );
  return (
    <p role="status" data-phase={state.phase} className={`flex items-center gap-2 ${TYPE.bodyMuted}`}>
      {busy ? <AlfredOrb doing={state.phase === 'working' ? 'searching' : 'connecting'} fallback={mic} /> : mic}
      {words}
    </p>
  );
}

/** One spoken session, drawn: the status, what was said, what Alfred found
 *  and drafted, and what waits for a second Yes. It holds no rules: every
 *  part comes from the session's state (features/voice/session.ts). */
export function VoiceView({ state, onSay }: { state: VoiceState; onSay: (text: string) => void }) {
  const [text, setText] = useState('');
  const endRef = useRef<HTMLLIElement>(null);
  const said = state.lines.length ? state.lines[state.lines.length - 1].text.length : 0;
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'end' });
  }, [state.lines.length, said]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) return;
    onSay(text);
    setText('');
  };
  const over = state.phase === 'ended';

  return (
    <div className="flex flex-col gap-4 p-4">
      <Status state={state} />
      {state.micNote && !over ? <Banner>{state.micNote}</Banner> : null}
      {state.error ? <Banner tone="warning">{state.error}</Banner> : null}
      {over && !state.error ? <p className={TYPE.bodyMuted}>{VOICE.ENDED}</p> : null}

      {state.lines.length > 0 ? (
        <ul aria-label={VOICE.CONVERSATION} className="flex flex-col gap-2">
          {state.lines.map((line) =>
            line.role === 'alfred' ? (
              <li key={line.id} className="flex items-end gap-2">
                <span aria-hidden="true" className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-subtle text-ink-muted">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                <p data-line="alfred" className={ALFRED_LINE}>
                  <span className="sr-only">{`${VOICE.ALFRED}: `}</span>
                  {line.text}
                </p>
              </li>
            ) : (
              <li key={line.id} className="flex">
                <p data-line="you" className={YOUR_LINE}>
                  <span className="sr-only">{`${VOICE.YOU}: `}</span>
                  {line.text}
                </p>
              </li>
            ),
          )}
          <li ref={endRef} aria-hidden="true" />
        </ul>
      ) : null}

      {state.brief && state.brief.items.length > 0 ? (
        <Card pad="none" aria-label={VOICE.BRIEF}>
          <CardHeader title={VOICE.BRIEF} level={3} meta={String(state.brief.waiting)} />
          <CardBody>
            <ol className="flex flex-col gap-2">
              {state.brief.items.map((item) => (
                <li key={item.ref} className="flex min-w-0 items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-col">
                    <span className={`${TYPE.body} truncate`}>{item.title}</span>
                    {item.customer ? <span className={TYPE.meta}>{item.customer}</span> : null}
                  </div>
                  {item.priority === 'high' ? <Badge>{VOICE.HIGH}</Badge> : null}
                </li>
              ))}
            </ol>
          </CardBody>
        </Card>
      ) : null}

      {state.finding ? (
        <Card pad="none" aria-label={VOICE.FINDING}>
          <CardHeader title={VOICE.FINDING} level={3} meta={state.finding.customer ?? undefined} />
          <CardBody>
            <div className="flex flex-col gap-2">
              {state.finding.diagnosis ? <p className={TYPE.body}>{state.finding.diagnosis}</p> : null}
              {state.finding.findings.length > 0 ? (
                <ul className="flex list-disc flex-col gap-1 pl-5">
                  {state.finding.findings.map((finding) => (
                    <li key={finding} className={TYPE.body}>
                      {finding}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          </CardBody>
        </Card>
      ) : null}

      {state.draft ? (
        <Card pad="none" aria-label={VOICE.DRAFT}>
          <CardHeader title={VOICE.DRAFT} level={3} />
          <CardBody>
            <div className="flex flex-col gap-2">
              {state.draft.to ? <p className={TYPE.bodyMuted}>{`${VOICE.TO}: ${state.draft.to}`}</p> : null}
              {state.draft.subject ? <p className={TYPE.label}>{state.draft.subject}</p> : null}
              <p className={`${TYPE.body} max-w-[68ch] whitespace-pre-wrap`}>{state.draft.body}</p>
            </div>
          </CardBody>
        </Card>
      ) : null}

      {state.pending && !over ? <Banner tone="warning">{VOICE.CONFIRM_HINT}</Banner> : null}

      {over ? null : (
        <form onSubmit={submit} className="flex items-center gap-2">
          <input
            aria-label={VOICE.TYPE_LABEL}
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={VOICE.TYPE_PLACEHOLDER}
            autoComplete="off"
            className={INPUT}
          />
          <button type="submit" disabled={!text.trim()} className={BUTTON}>
            {VOICE.SEND}
          </button>
        </form>
      )}
    </div>
  );
}
