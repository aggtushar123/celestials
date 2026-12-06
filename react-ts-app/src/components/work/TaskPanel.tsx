import { useId, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { Sparkles } from 'lucide-react';
import { bundleHref } from '../../features/work/feed';
import { withoutTask } from '../../features/work/taskParam';
import { askAlfredOnTask, isMissing, readRefusal } from '../../features/work/workApi';
import { useSubmitOnce } from '../plans/useSubmitOnce';
import { VoiceButton } from '../voice/VoiceButton';
import { BUTTON, TYPE } from '../ui';
import { WORK } from '../../features/work/workText';
import type { TaskDetail, TaskEvent } from '../../features/work/workTypes';
import { SECTION_TITLE } from '../brain/styles';
import { ActivityTrail } from './ActivityTrail';
import { CommentBox } from './CommentBox';
import { TaskFacts } from './TaskFacts';
import { TaskFields } from './TaskFields';

/** The panel's body (spec §1.5): the fields, the facts, then the activity. */
export function TaskPanel({
  task,
  onReplace,
  onAppend,
  onMissing,
}: {
  task: TaskDetail;
  onReplace: (task: TaskDetail) => void;
  onAppend: (event: TaskEvent) => void;
  /** A write answered 404 (a hand-off took the task out of reach). */
  onMissing: () => void;
}) {
  const activityId = useId();
  return (
    <div className="flex flex-col gap-5">
      {task.agent_item ? <AgentItem item={task.agent_item} /> : canAskAlfred(task) ? <AskAlfred task={task} onReplace={onReplace} onMissing={onMissing} /> : null}
      <TaskFields task={task} onReplace={onReplace} onMissing={onMissing} />
      <TaskFacts task={task} />
      <section aria-labelledby={activityId} className="flex flex-col gap-3 border-t border-line-subtle pt-4">
        <h3 id={activityId} className={SECTION_TITLE}>
          {WORK.ACTIVITY}
        </h3>
        <ActivityTrail events={task.events} />
        <CommentBox taskId={task.id} onAdded={onAppend} onMissing={onMissing} />
      </section>
    </div>
  );
}

const AGENT_ITEM = {
  LEAD: 'Alfred can help with this.',
  OPEN: 'Open',
  OPEN_LABEL: (title: string) => `Open ${title}`,
} as const;

const ASK_ALFRED = {
  LEAD: 'Want Alfred to work on this?',
  WHAT: 'He looks into the record first, then proposes the next steps for your yes or no.',
  ASK: 'Ask Alfred',
  ASKING: 'Asking…',
  FAILED: "Alfred couldn't take this one just now.",
} as const;

/** Alfred diagnoses a record: an open task on a customer or an account. */
function canAskAlfred(task: TaskDetail): boolean {
  return task.parent_type !== null && task.status !== 'completed';
}

/** Ask Alfred on a task (owner, 2026-12-06): makes the reader's own item for
 *  it and opens it. Nothing runs until they answer its first question. */
function AskAlfred({ task, onReplace, onMissing }: { task: TaskDetail; onReplace: (task: TaskDetail) => void; onMissing: () => void }) {
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const { busy, run } = useSubmitOnce();

  async function ask() {
    setError(null);
    const outcome = await run(() => askAlfredOnTask(task.id));
    if (!outcome) return;
    if (outcome.ok) {
      onReplace({ ...task, agent_item: outcome.value });
      navigate(bundleHref(pathname, withoutTask(params), outcome.value.bundle_id));
      return;
    }
    if (isMissing(outcome.error)) {
      onMissing();
      return;
    }
    setError(readRefusal(outcome.error, ASK_ALFRED.FAILED).form ?? ASK_ALFRED.FAILED);
  }

  return (
    <section data-part="ask-alfred" aria-label={ASK_ALFRED.LEAD} className="flex items-start gap-3 rounded-lg border border-line bg-subtle px-3 py-2.5">
      <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <p className={`${TYPE.body} font-semibold`}>{ASK_ALFRED.LEAD}</p>
        <p className={TYPE.bodyMuted}>{ASK_ALFRED.WHAT}</p>
        {error ? (
          <p role="alert" className={`${TYPE.meta} text-danger`}>
            {error}
          </p>
        ) : null}
      </div>
      <div className="flex shrink-0 flex-col items-stretch gap-2">
        <button type="button" onClick={ask} disabled={busy} className={BUTTON}>
          {busy ? ASK_ALFRED.ASKING : ASK_ALFRED.ASK}
        </button>
        {/* By voice: the session opens on this task (shown only where voice is on). */}
        <VoiceButton about={`task:${task.id}`} />
      </div>
    </section>
  );
}

/** A to-do from a Slack tag (owner, 2026-10-19): the item made from the same
 *  message, with the question it asks now, one click away. */
function AgentItem({ item }: { item: NonNullable<TaskDetail['agent_item']> }) {
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  return (
    <section data-part="agent-item" aria-label={item.title} className="flex items-start gap-3 rounded-lg border border-line bg-subtle px-3 py-2.5">
      <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <p className={`${TYPE.body} font-semibold`}>{AGENT_ITEM.LEAD}</p>
        <p className={`${TYPE.bodyMuted} break-words`}>{item.question || item.title}</p>
      </div>
      <div className="flex shrink-0 flex-col items-stretch gap-2">
        <Link to={bundleHref(pathname, withoutTask(params), item.bundle_id)} aria-label={AGENT_ITEM.OPEN_LABEL(item.title)} className={BUTTON}>
          {AGENT_ITEM.OPEN}
        </Link>
        <VoiceButton about={`bundle:${item.bundle_id}`} />
      </div>
    </section>
  );
}
