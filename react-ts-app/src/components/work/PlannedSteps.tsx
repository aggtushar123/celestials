import { useId, useState, type ReactNode } from 'react';
import { OUTSIDE } from '../../features/agents/bundleText';
import type { Bundle, BundleStep, PickValue } from '../../features/agents/bundleTypes';
import { PLANNED, addressesOf, createdText } from '../../features/agents/plannedText';
import { Card, QUIET, TYPE } from '../ui';
import { EmailCard, EmailEditor } from './GuidedEmail';
import { AgentBubble } from './GuidedParts';
import { PickSelect } from './PickSelect';
import { PlaceholderText } from './PlaceholderText';
import { StepLinks } from './StepLinks';
import { usePickList } from './usePickList';
import type { Guided } from './useGuided';

const text = (step: BundleStep, key: string) => (typeof step.fields[key] === 'string' ? String(step.fields[key]) : '');

/** Guided diagnose demo D3: a planned step's card, under the question asked now. */
export function PlannedAsk({ step, bundle, guided, fresh }: { step: BundleStep; bundle: Bundle; guided: Guided; fresh: boolean }) {
  let card: ReactNode;
  if (step.kind === 'jira.create') card = <JiraCard step={step} bundle={bundle} guided={guided} />;
  else if (step.kind === 'mail.send_reply') card = guided.editing ? <EmailEditor guided={guided} /> : <ReplyCard step={step} />;
  else card = <SlackCard step={step} />;
  return (
    <li data-part="planned-card" className={`ml-8 flex max-w-[calc(100%-2rem)] flex-col gap-1 sm:max-w-[80%] ${fresh ? 'animate-fade-up' : ''}`.trim()}>
      {card}
    </li>
  );
}

function JiraCard({ step, bundle, guided }: { step: BundleStep; bundle: Bundle; guided: Guided }) {
  const id = useId();
  const jira = step.preview.jira;
  const [changing, setChanging] = useState(false);
  const project = jira?.project || text(step, 'project');
  const mayChange = step.can_run && step.editable.includes('assignee');
  const people = usePickList({ bundleId: bundle.id, stepId: step.id, list: 'jira_assignees', project, enabled: changing && mayChange });
  const picked = guided.picked.assignee as PickValue | undefined;
  const shown = picked?.name ?? jira?.assignee?.name ?? null;
  const summary = jira?.summary || text(step, 'summary');
  return (
    <Card as="article" aria-label={summary || step.title}>
      <div className="flex flex-col gap-2">
        <p className={`${TYPE.body} break-words font-semibold`}>{summary}</p>
        <dl className={`flex flex-col gap-1 ${TYPE.meta}`}>
          {project ? (
            <div className="flex min-w-0 gap-2">
              <dt className="w-20 shrink-0">{PLANNED.PROJECT}</dt>
              <dd className="min-w-0 text-ink">{project}</dd>
            </div>
          ) : null}
          <div className="flex min-w-0 flex-wrap items-center gap-x-2">
            <dt className="w-20 shrink-0">{PLANNED.ASSIGNEE}</dt>
            <dd className="min-w-0 text-ink">{shown ?? PLANNED.NOBODY}</dd>
            {mayChange ? (
              <button type="button" aria-expanded={changing} onClick={() => setChanging(!changing)} className={QUIET}>
                {changing ? PLANNED.DONE : PLANNED.CHANGE}
              </button>
            ) : null}
          </div>
        </dl>
        {changing ? (
          <PickSelect id={`${id}-assignee`} label={OUTSIDE.ASSIGNEE} list="jira_assignees" state={people.state} retry={people.retry} value={picked ?? null} onChange={(value) => value && guided.setPicked((prev) => ({ ...prev, assignee: value }))} error={guided.fieldErrors.assignee} />
        ) : null}
      </div>
    </Card>
  );
}

function ReplyCard({ step }: { step: BundleStep }) {
  const mail = step.preview.mail;
  return (
    <>
      <EmailCard to={addressesOf(step.fields.to) || (mail?.to ?? []).join(', ')} from={mail?.from ?? ''} subject={text(step, 'subject') || mail?.subject || ''} body={text(step, 'body') || mail?.excerpt || ''} />
      <p data-part="threading" className={TYPE.meta}>
        {mail?.threaded ? PLANNED.WILL_THREAD : PLANNED.WILL_QUOTE}
      </p>
    </>
  );
}

function SlackCard({ step }: { step: BundleStep }) {
  const slack = step.preview.slack;
  const body = text(step, 'text') || slack?.excerpt || '';
  return (
    <Card as="article" aria-label={PLANNED.SLACK_REPLY}>
      <div className="flex flex-col gap-2">
        <p className={TYPE.label}>{PLANNED.SLACK_REPLY}</p>
        <p className={`${TYPE.body} max-w-[68ch] whitespace-pre-line break-words`}>
          <PlaceholderText text={body} placeholders={step.placeholders.filter((p) => p.field === 'text')} />
        </p>
        {slack?.channel ? <p className={TYPE.meta}>{[slack.channel, slack.as].filter(Boolean).join(' · ')}</p> : null}
      </div>
    </Card>
  );
}

/** What a planned step did (frontend Decision 5). */
export function PlannedResult({ step, fresh }: { step: BundleStep; fresh: boolean }) {
  const p = step.preview;
  let line = step.title;
  if (step.kind === 'jira.create') {
    const key = String(step.outputs.ticket_key ?? '');
    // A note means it went unassigned (GD-20).
    if (key) line = createdText(key, step.note ? null : p.jira?.assignee?.name ?? null);
  } else if (step.kind === 'mail.send_reply') line = p.mail?.threaded ? PLANNED.IN_THREAD : PLANNED.NEW_EMAIL;
  else if (step.kind === 'slack.reply') line = PLANNED.POSTED;
  return (
    <AgentBubble fresh={fresh} part="planned-result">
      <p>{line}</p>
      {step.note ? <p className="text-ink-muted">{step.note}</p> : null}
      <StepLinks links={step.links ?? []} />
    </AgentBubble>
  );
}
