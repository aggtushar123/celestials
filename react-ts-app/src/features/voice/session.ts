// A spoken session as the screen draws it: what was said, what Alfred is
// doing, and what is waiting for a second Yes. Built only from the voice
// socket's messages (API contract, `voice`), so the screen holds no rules.

export type Phase = 'connecting' | 'listening' | 'working' | 'speaking' | 'ended';

export interface Line {
  id: number;
  role: 'user' | 'alfred';
  text: string;
}

export interface Draft {
  to: string;
  subject: string;
  body: string;
}

export interface BriefItem {
  ref: string;
  title: string;
  customer: string | null;
  priority: 'high' | 'normal';
}

/** What a tool answered with; every key optional (contract). */
export interface ToolResult {
  error?: string;
  ref?: string;
  waiting?: number;
  items?: BriefItem[];
  customer?: string | null;
  question?: string;
  draft?: Draft;
  needs_confirmation?: boolean;
  will?: string;
  confirmed?: boolean;
  changed?: boolean;
  stopped?: boolean;
  ran?: { diagnosis?: string; findings?: string[]; drafted?: Draft | string; sent_to?: string; failed?: string; done?: string };
}

export type ServerMessage =
  | { type: 'ready' }
  | { type: 'transcript'; role: 'user' | 'alfred'; text: string; typed?: boolean }
  | { type: 'tool'; name: string; state: 'running' }
  | { type: 'tool'; name: string; state: 'done'; result: ToolResult }
  | { type: 'interrupted' }
  | { type: 'turn_complete' }
  | { type: 'error'; detail: string };

export interface Session {
  phase: Phase;
  /** What Alfred is doing while `phase` is working. */
  working: string;
  lines: Line[];
  /** Whether the last line may still grow. */
  open: boolean;
  /** The brief, once asked for. */
  brief: { waiting: number; items: BriefItem[] } | null;
  /** What Alfred last found on the item in hand. */
  finding: { customer: string | null; diagnosis: string; findings: string[] } | null;
  /** The email in hand, as it would be sent. */
  draft: Draft | null;
  /** The item waiting for "confirm", and what confirming does. */
  pending: { ref: string; will: string } | null;
  /** The last thing done, in a few words. */
  done: string;
  /** Why the session ended, when it did not end by choice. */
  error: string;
}

export const START: Session = {
  phase: 'connecting',
  working: '',
  lines: [],
  open: false,
  brief: null,
  finding: null,
  draft: null,
  pending: null,
  done: '',
  error: '',
};

/** What Alfred is doing while a tool runs, for the status line. */
export const WORKING: Record<string, string> = {
  whats_waiting: 'Checking what is waiting',
  my_tasks: 'Checking your tasks',
  work_on_task: 'Starting on it',
  complete_task: 'Marking it done',
  open_item: 'Opening it',
  answer: 'Working on it',
  change_draft: 'Changing the draft',
  confirm: 'Sending',
  find_customer: 'Looking them up',
  customer_summary: 'Reading their record',
};

function said(state: Session, role: Line['role'], text: string, typed = false): Session {
  const last = state.lines[state.lines.length - 1];
  // Typed words are whole: a line of their own, which speech never grows.
  if (typed) return { ...state, lines: [...state.lines, { id: (last?.id ?? 0) + 1, role, text }], open: false };
  if (state.open && last && last.role === role) {
    const lines = [...state.lines.slice(0, -1), { ...last, text: last.text + text }];
    return { ...state, lines };
  }
  const id = (last?.id ?? 0) + 1;
  return { ...state, lines: [...state.lines, { id, role, text }], open: true };
}

function ranWords(ran: NonNullable<ToolResult['ran']>): string {
  if (ran.sent_to) return `Sent to ${ran.sent_to}`;
  if (ran.failed) return ran.failed;
  if (ran.drafted) return 'Draft written';
  if (ran.diagnosis !== undefined) return 'Diagnosis ready';
  return ran.done ?? '';
}

function applied(state: Session, result: ToolResult): Session {
  // A refusal changes nothing on screen: Alfred says it.
  if (result.error && result.confirmed === undefined) return state;
  let next = state;
  if (result.items) next = { ...next, brief: { waiting: result.waiting ?? result.items.length, items: result.items } };
  if (result.ran?.diagnosis !== undefined) {
    next = { ...next, finding: { customer: result.customer ?? null, diagnosis: result.ran.diagnosis, findings: result.ran.findings ?? [] } };
  }
  if (result.ran && typeof result.ran.drafted === 'object') next = { ...next, draft: result.ran.drafted };
  if (result.draft) next = { ...next, draft: result.draft };
  if (result.ran) next = { ...next, done: ranWords(result.ran) };
  if (result.needs_confirmation && result.ref) next = { ...next, pending: { ref: result.ref, will: result.will ?? 'Send it' } };
  // A changed draft, a sent one or a stopped item waits for nothing.
  if (result.changed || result.confirmed || result.stopped) next = { ...next, pending: null };
  if (result.ran?.sent_to || result.stopped) next = { ...next, draft: null };
  if (result.stopped) next = { ...next, done: 'Stopped' };
  return next;
}

export function reduce(state: Session, message: ServerMessage): Session {
  if (state.phase === 'ended') return state;
  switch (message.type) {
    case 'ready':
      return { ...state, phase: 'listening' };
    case 'transcript': {
      const next = said(state, message.role, message.text, message.typed === true);
      return message.role === 'alfred' ? { ...next, phase: 'speaking' } : next;
    }
    case 'tool':
      if (message.state === 'running') return { ...state, phase: 'working', working: WORKING[message.name] ?? 'Working', open: false };
      return applied(state, message.result);
    case 'interrupted':
    case 'turn_complete':
      return { ...state, phase: 'listening', open: false };
    case 'error':
      return { ...state, phase: 'ended', open: false, error: message.detail };
  }
}

/** The socket closed: by choice (`error` empty) or not. */
export const ended = (state: Session, error = ''): Session =>
  state.phase === 'ended' ? state : { ...state, phase: 'ended', open: false, error };
