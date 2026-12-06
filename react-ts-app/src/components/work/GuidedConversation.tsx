import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { BUNDLE, OUTSIDE, isAppPath } from '../../features/agents/bundleText';
import type { Bundle, BundleStep } from '../../features/agents/bundleTypes';
import { CHOICE, askDraft, chosenLabel, isChoice } from '../../features/agents/messageChoice';
import { askAbout } from './askAbout';
import { GUIDED, SUMMARY, doneText, onTimelineText, onlyOwnerText, questionOf, readsText, sentText, summaryHiddenFor, summaryHiddenText, threadOf, type ThreadEntry } from '../../features/agents/guidedText';
import { portfolioReadsText } from '../../features/agents/portfolioDeck';
import { onlyRunnerText, salesReadsText } from '../../features/agents/salesReport';
import { recordPath } from '../../features/brain/deskText';
import { LINK } from '../brain/styles';
import { BUTTON, Badge, FORM_ALERT, NUM, PRIMARY, QUIET, TYPE } from '../ui';
import { AgentBubble, Finding, TypingDots, YouBubble } from './GuidedParts';
import { AlfredOrb } from '../shared/AlfredOrb';
import { orbForStep } from '../shared/orbStates';
import { EmailCard, EmailEditor } from './GuidedEmail';
import { PlannedAsk, PlannedResult } from './PlannedSteps';
import { isPlannedCard } from '../../features/agents/plannedText';
import { BundleSource } from './BundleSource';
import { PortfolioDeckResult } from './PortfolioDeck';
import { OnePagerResult } from './OnePager';
import { onePagerReadsText } from '../../features/agents/onePager';
import { DIAGNOSE } from '../../features/agents/diagnoseText';
import { DiagnoseFacts } from './DiagnoseFacts';
import { DiagnoseRelated } from './DiagnoseRelated';
import { JiraProjectChoice } from './JiraProjectChoice';
import { needsProject } from '../../features/agents/jiraProject';
import { SalesReportResult } from './SalesReport';
import { StepLinks } from './StepLinks';
import type { Guided } from './useGuided';

/** The guided bundle as a conversation (guided agent, 2026-10-18): where
 *  it came from, then the agent's questions and results and the reader's
 *  answers, one step at a time. Drawn in place of the checklist at every
 *  width; the answers are in GuidedAnswerBar, pinned under it. */
export function GuidedConversation({ guided }: { guided: Guided }) {
  const bundle = guided.bundle as Bundle;
  const thread = threadOf(bundle);
  // Lines already there when the panel opened never animate; new ones fade up once.
  const [initial] = useState(() => new Set(thread.map((entry) => entry.key)));
  const pending = guided.pending;
  const workingRef = useRef<HTMLLIElement>(null);
  const running = pending && pending.what !== 'stop' ? bundle.steps.find((step) => step.id === pending.step) ?? null : null;
  useEffect(() => {
    if (pending) workingRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [pending]);
  // After each answer focus moves to the newest agent bubble (the thread is also a polite live region).
  const threadRef = useRef<HTMLOListElement>(null);
  const answered = guided.answered;
  useEffect(() => {
    if (answered === 0) return;
    const frame = window.requestAnimationFrame(() => {
      const bubbles = threadRef.current?.querySelectorAll<HTMLElement>('[data-bubble="agent"]');
      bubbles?.[bubbles.length - 1]?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [answered]);
  return (
    <div className="flex flex-col gap-4">
      {bundle.priority === 'high' ? (
        <p>
          <Badge tone="warning">{GUIDED.PRIORITY}</Badge>
        </p>
      ) : null}
      <BundleSource source={bundle.source} />
      <ol ref={threadRef} aria-label={GUIDED.THREAD} aria-live="polite" className="flex flex-col gap-3">
        {thread.map((entry) => (
          <Line key={entry.key} entry={entry} bundle={bundle} guided={guided} fresh={!initial.has(entry.key)} hideFailed={running !== null} />
        ))}
        {pending?.what === 'stop' ? <YouBubble answer="not-now" fresh /> : null}
        {running && pending?.what === 'run' ? <YouBubble answer="yes" text={pending.label} fresh /> : null}
        {running || pending?.what === 'stop' ? (
          <li ref={workingRef} className="flex items-end gap-2" data-part="working">
            <span aria-hidden="true" className="h-6 w-6 shrink-0" />
            <div role="status" className={`flex max-w-[85%] flex-col gap-1 rounded-xl rounded-tl-sm bg-subtle px-3 py-2 ${TYPE.body}`}>
              <span className="inline-flex items-center gap-2">
                <AlfredOrb doing={orbForStep(running?.kind ?? null)} fallback={<TypingDots />} />
                {GUIDED.WORKING}
              </span>
              {running?.kind === 'record.diagnose' && running.preview.diagnose ? <span className={TYPE.meta}>{readsText(running.preview.diagnose.reads)}</span> : null}
              {running?.kind === 'report.sales' && running.preview.sales_report ? <span className={`${TYPE.meta} ${NUM}`}>{salesReadsText(running.preview.sales_report.counts)}</span> : null}
              {running?.kind === 'report.portfolio' && running.preview.portfolio_deck ? <span className={`${TYPE.meta} ${NUM}`}>{portfolioReadsText(running.preview.portfolio_deck.counts)}</span> : null}
              {running?.kind === 'report.onepager' && running.preview.one_pager ? <span className={`${TYPE.meta} ${NUM}`}>{onePagerReadsText(running.preview.one_pager)}</span> : null}
            </div>
          </li>
        ) : null}
      </ol>
      {guided.notice ? (
        <p role="status" className={TYPE.bodyMuted}>
          {guided.notice}
        </p>
      ) : null}
      {guided.error ? (
        <p role="alert" className={FORM_ALERT}>
          {guided.error}
        </p>
      ) : null}
    </div>
  );
}

function Line({ entry, bundle, guided, fresh, hideFailed }: { entry: ThreadEntry; bundle: Bundle; guided: Guided; fresh: boolean; hideFailed: boolean }) {
  if (entry.kind === 'stopped')
    return (
      <AgentBubble fresh={fresh} part="stopped">
        <p className="text-ink-muted">{GUIDED.STOPPED}</p>
      </AgentBubble>
    );
  if (!('step' in entry)) return <Done bundle={bundle} fresh={fresh} />;
  const step = entry.step;
  if (entry.kind === 'ask')
    return (
      <>
        <AgentBubble fresh={fresh} part="question">
          <p className="break-words">{questionOf(step)}</p>
          {step.kind === 'record.diagnose' && typeof step.preview.diagnose?.context === 'string' ? (
            <p data-part="context" className={TYPE.meta}>
              {step.preview.diagnose.context}
            </p>
          ) : null}
          {step.kind === 'report.sales' && step.status === 'proposed' && step.preview.sales_report ? (
            <p data-part="reads" className={`${TYPE.meta} ${NUM}`}>
              {salesReadsText(step.preview.sales_report.counts)}
            </p>
          ) : null}
          {step.kind === 'report.onepager' && step.status === 'proposed' && step.preview.one_pager ? (
            <p data-part="reads" className={`${TYPE.meta} ${NUM}`}>
              {onePagerReadsText(step.preview.one_pager)}
            </p>
          ) : null}
          {step.kind === 'report.portfolio' && step.status === 'proposed' && step.preview.portfolio_deck ? (
            <p data-part="reads" className={`${TYPE.meta} ${NUM}`}>
              {portfolioReadsText(step.preview.portfolio_deck.counts)}
            </p>
          ) : null}
        </AgentBubble>
        {step.status === 'proposed' && step.id === guided.next?.id ? <ProjectAnswer step={step} bundle={bundle} guided={guided} fresh={fresh} /> : null}
        {step.status === 'proposed' && step.id === guided.next?.id && isPlannedCard(step) && !needsProject(step) ? <PlannedAsk step={step} bundle={bundle} guided={guided} fresh={fresh} /> : null}
      </>
    );
  if (entry.kind === 'yes') return <YouBubble answer="yes" text={isChoice(step) ? chosenLabel(step) : null} fresh={fresh} />;
  if (entry.kind === 'not-now') return <YouBubble answer="not-now" fresh={fresh} />;
  if (entry.kind === 'state')
    return (
      <AgentBubble fresh={fresh} part="state">
        <p className="text-ink-muted">{step.note || stepWord(step)}</p>
      </AgentBubble>
    );
  if (entry.kind === 'failed') {
    // A retry on its way draws the working bubble in its place.
    if (hideFailed && guided.pending?.what === 'retry' && guided.pending.step === step.id) return null;
    // A failed Jira step with no project asks which, and the answer retries it.
    if (needsProject(step) && step.can_run)
      return (
        <>
          <AgentBubble fresh={fresh} part="failed">
            <p className={FORM_ALERT}>{step.error}</p>
            <p className="break-words">{questionOf(step)}</p>
          </AgentBubble>
          <ProjectAnswer step={step} bundle={bundle} guided={guided} fresh={fresh} />
        </>
      );
    return (
      <AgentBubble fresh={fresh} part="failed">
        <p className={FORM_ALERT}>{step.error}</p>
        <button type="button" onClick={() => guided.retry(step.id)} aria-disabled={guided.pending !== null || undefined} className={`${BUTTON} self-start`}>
          {BUNDLE.RETRY}
        </button>
      </AgentBubble>
    );
  }
  return <Result step={step} bundle={bundle} guided={guided} fresh={fresh} />;
}

/** Jira project choice: the projects to answer with, or the project to make, under the question. */
function ProjectAnswer({ step, bundle, guided, fresh }: { step: BundleStep; bundle: Bundle; guided: Guided; fresh: boolean }) {
  if (!needsProject(step) || !step.can_run) return null;
  return (
    <li data-part="project-choice" className={`ml-8 max-w-[calc(100%-2rem)] sm:max-w-[80%] ${fresh ? 'animate-fade-up' : ''}`.trim()}>
      <JiraProjectChoice
        bundle={bundle}
        step={step}
        mode="guided"
        held={guided.pending !== null}
        error={guided.fieldErrors.project}
        onChoose={(key) => guided.choose(step.id, { project: key })}
        onCreated={(next) => guided.created(next, step.id)}
        onLost={guided.lose}
        onStale={guided.reload}
        onBusy={guided.setMaking}
      />
    </li>
  );
}

function stepWord(step: BundleStep): string {
  if (step.status === 'rejected') return BUNDLE.REJECTED_STEP;
  if (step.status === 'undone') return BUNDLE.UNDONE;
  return BUNDLE.SKIPPED;
}

/** An applied step's answer, by kind. */
function Result({ step, bundle, guided, fresh }: { step: BundleStep; bundle: Bundle; guided: Guided; fresh: boolean }) {
  const p = step.preview;
  if (step.kind === 'record.diagnose' && p.diagnose) {
    const d = p.diagnose;
    return (
      <AgentBubble fresh={fresh} part="diagnosis">
        {d.summary_hidden ? <p className="text-ink-muted">{summaryHiddenText(bundle.run_by?.name ?? 'its runner')}</p> : d.summary ? <p className="max-w-[68ch] break-words">{d.summary}</p> : null}
        {d.findings.length > 0 ? (
          <div className="flex flex-col gap-2">
            <p className={TYPE.label}>{d.facts ? DIAGNOSE.FINDINGS : GUIDED.FINDINGS}</p>
            <ul className="flex flex-col gap-2">
              {d.findings.map((finding, index) => (
                <Finding key={`${index}-${finding.text}`} finding={finding} />
              ))}
            </ul>
          </div>
        ) : null}
        {d.related ? <DiagnoseRelated related={d.related} /> : null}
        {d.facts ? <DiagnoseFacts facts={d.facts} record={bundle.record?.name ?? d.record} /> : null}
      </AgentBubble>
    );
  }
  if (step.kind === 'report.sales' && p.sales_report) {
    const s = p.sales_report;
    if (!s.report)
      return (
        <AgentBubble fresh={fresh} part="report-hidden">
          <p className="text-ink-muted">{onlyRunnerText(bundle.run_by?.name ?? 'its runner')}</p>
        </AgentBubble>
      );
    // Nothing else is asked once the report is in: Download may be the panel's primary.
    return <SalesReportResult report={s.report} downloadUrl={s.download_url} fresh={fresh} primary={!guided.showsBar} />;
  }
  if (step.kind === 'report.portfolio' && p.portfolio_deck) {
    const d = p.portfolio_deck;
    if (!d.report)
      return (
        <AgentBubble fresh={fresh} part="report-hidden">
          <p className="text-ink-muted">{onlyRunnerText(bundle.run_by?.name ?? 'its runner')}</p>
        </AgentBubble>
      );
    return <PortfolioDeckResult report={d.report} downloadUrl={d.download_url} fresh={fresh} primary={!guided.showsBar} />;
  }
  if (step.kind === 'report.onepager' && p.one_pager) {
    const o = p.one_pager;
    if (!o.report)
      return (
        <AgentBubble fresh={fresh} part="report-hidden">
          <p className="text-ink-muted">{onlyRunnerText(bundle.run_by?.name ?? 'its runner')}</p>
        </AgentBubble>
      );
    return <OnePagerResult report={o.report} downloadUrl={o.download_url} fresh={fresh} primary={!guided.showsBar} />;
  }
  if (step.kind === 'record.summary' && p.summary) {
    const s = p.summary;
    return (
      <AgentBubble fresh={fresh} part="summary">
        {s.text === null ? (
          <p className="text-ink-muted">{summaryHiddenFor(bundle.run_by?.name ?? 'its runner')}</p>
        ) : (
          <p className="max-w-[68ch] whitespace-pre-line break-words">{s.text}</p>
        )}
        {s.text !== null && s.in_reply ? <p className="text-ink-muted">{SUMMARY.IN_REPLY}</p> : null}
      </AgentBubble>
    );
  }
  if (step.kind === 'mail.compose' && p.compose) {
    const c = p.compose;
    if (c.private || c.body === null)
      return (
        <AgentBubble fresh={fresh} part="draft-hidden">
          <p className="text-ink-muted">{onlyOwnerText(c.owner ?? 'its owner')}</p>
        </AgentBubble>
      );
    // The send step asked now holds the draft's editable fields: Edit turns this card into them.
    const send = guided.next?.kind === 'mail.send_draft' ? guided.next : null;
    return (
      <>
        <AgentBubble fresh={fresh} part="draft">
          <p>{GUIDED.DRAFT_IS_READY}</p>
        </AgentBubble>
        <li className={`ml-8 max-w-[calc(100%-2rem)] sm:max-w-[80%] ${fresh ? 'animate-fade-up' : ''}`.trim()}>
          {guided.editing && send ? <EmailEditor guided={guided} /> : <EmailCard to={c.to ? (c.to.address ? `${c.to.name} <${c.to.address}>` : c.to.name) : ''} from={c.from ?? ''} subject={c.subject ?? ''} body={c.body} />}
        </li>
      </>
    );
  }
  if (step.kind === 'mail.send_draft' && p.send) {
    const s = p.send;
    return (
      <AgentBubble fresh={fresh} part="sent">
        <p>{sentText(s.to?.name ?? '', s.from)}</p>
        {s.shared && bundle.record ? <p className="text-ink-muted">{onTimelineText(bundle.record.name)}</p> : null}
        <StepLinks links={step.links ?? []} />
      </AgentBubble>
    );
  }
  if (isPlannedCard(step)) return <PlannedResult step={step} fresh={fresh} />;
  return (
    <AgentBubble fresh={fresh} part="applied">
      <p>{step.title}</p>
      {step.note ? <p className="text-ink-muted">{step.note}</p> : null}
      <StepLinks links={step.links ?? []} />
    </AgentBubble>
  );
}

function Done({ bundle, fresh }: { bundle: Bundle; fresh: boolean }) {
  const record = bundle.record;
  return (
    <AgentBubble fresh={fresh} part="done">
      <p>{doneText(record?.name ?? null)}</p>
      <div className="flex flex-wrap gap-x-3">
        <Link to={`/work?queue=history&bundle=${bundle.id}`} className={LINK}>
          {GUIDED.OPEN_HISTORY}
        </Link>
        {record && record.can_open !== false ? (
          <Link to={recordPath(record)} className={LINK}>
            {record.name}
          </Link>
        ) : null}
      </div>
    </AgentBubble>
  );
}

/** The answers, pinned under the thread: Yes (the panel's one primary) and
 *  Not now for the step asked now, plus Edit for the email before it goes.
 *  A step the reader may not run says why, with where to set it up. */
export function GuidedAnswerBar({ guided }: { guided: Guided }) {
  const bundle = guided.bundle;
  if (!bundle || !guided.showsBar) return null;
  const step = guided.next;
  const canStop = bundle.can_stop === true;
  const held = guided.pending !== null || guided.making || undefined;
  const mayEdit = (step?.kind === 'mail.send_draft' || step?.kind === 'mail.send_reply') && step.can_run && step.editable.length > 0;
  const notNow = canStop ? (
    <button type="button" onClick={guided.stop} aria-disabled={held} className={`${QUIET} flex-1 sm:flex-none`}>
      {GUIDED.NOT_NOW}
    </button>
  ) : null;
  if (step && isChoice(step)) return <ChoiceBar guided={guided} step={step} notNow={notNow} held={held} />;
  return (
    <div role="group" aria-label={GUIDED.ANSWER} className="flex flex-col gap-2">
      {step && !step.can_run && step.disabled_reason ? (
        <p className={TYPE.bodyMuted}>
          {step.disabled_reason}
          {step.disabled_link && isAppPath(step.disabled_link) ? (
            <>
              {' '}
              <Link to={step.disabled_link} className={LINK}>
                {OUTSIDE.OPEN_SETTING}
              </Link>
            </>
          ) : null}
        </p>
      ) : null}
      {step?.can_run && step.irreversible ? (
        <p data-part="cant-undo" className={`inline-flex items-center gap-1 self-end ${TYPE.meta}`}>
          <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
          {BUNDLE.CANT_UNDO}
        </p>
      ) : null}
      <div className="flex items-center gap-2 sm:justify-end">
        {notNow}
        {mayEdit ? (
          <button type="button" onClick={() => guided.edit(!guided.editing)} aria-disabled={held} aria-pressed={guided.editing} className={`${BUTTON} flex-1 justify-center sm:flex-none`}>
            {guided.editing ? GUIDED.CANCEL_EDIT : GUIDED.EDIT}
          </button>
        ) : null}
        {step?.can_run && !needsProject(step) ? (
          <button type="button" onClick={guided.yes} aria-disabled={held} className={`${PRIMARY} flex-1 justify-center sm:flex-none sm:min-w-24`}>
            {GUIDED.YES}
          </button>
        ) : null}
      </div>
    </div>
  );
}

/** Slack message choices (2026-10-19): the options for "What should I do?",
 *  the likeliest the panel's one primary, then Chat about this (the Ask pane,
 *  with the message ready) and Not now. */
function ChoiceBar({ guided, step, notNow, held }: { guided: Guided; step: BundleStep; notNow: ReactNode; held: true | undefined }) {
  const bundle = guided.bundle as Bundle;
  const choose = step.preview.choose;
  const options = choose?.options ?? [];
  const primary = choose?.primary ?? 'chat';
  const source = bundle.source?.kind === 'slack_message' ? bundle.source : null;
  const draft = source ? askDraft(source.sender, source.text || source.excerpt) : '';
  const chat = () => askAbout(draft, bundle.record?.name ?? null);
  return (
    <div role="group" aria-label={CHOICE.OPTIONS} className="flex flex-col gap-2">
      {step.can_run ? null : step.disabled_reason ? <p className={TYPE.bodyMuted}>{step.disabled_reason}</p> : null}
      <div className="flex flex-wrap items-center gap-2 sm:justify-end">
        {notNow}
        <button type="button" onClick={chat} aria-disabled={held} className={`${primary === 'chat' ? PRIMARY : BUTTON} flex-1 justify-center sm:flex-none`}>
          {CHOICE.CHAT}
        </button>
        {step.can_run
          ? options.map((option) => (
              <button
                key={option.key}
                type="button"
                data-choice={option.key}
                onClick={() => guided.pick(option.key, option.label)}
                aria-disabled={held}
                className={`${option.key === primary ? PRIMARY : BUTTON} flex-1 justify-center sm:flex-none`}
              >
                {option.label}
              </button>
            ))
          : null}
      </div>
    </div>
  );
}
