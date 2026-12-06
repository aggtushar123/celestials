import { describe, expect, it } from 'vitest';
import { START, ended, reduce, type ServerMessage, type Session } from './session';

const play = (messages: ServerMessage[], from: Session = START) => messages.reduce(reduce, from);
const done = (name: string, result: object): ServerMessage => ({ type: 'tool', name, state: 'done', result });
const DRAFT = { to: 'Ann Lee', subject: 'Our plan', body: 'Hi Ann,\n\nWe hear you.' };

describe('voice session state', () => {
  it('starts connecting and listens once the session is ready', () => {
    expect(START.phase).toBe('connecting');
    expect(play([{ type: 'ready' }]).phase).toBe('listening');
  });

  it('keeps typed words on a line of their own, apart from speech before and after', () => {
    const state = play([
      { type: 'ready' },
      { type: 'transcript', role: 'user', text: 'um, ' },
      { type: 'transcript', role: 'user', text: 'What needs me today?', typed: true },
      { type: 'transcript', role: 'user', text: 'and Uber' },
    ]);
    expect(state.lines.map((line) => line.text)).toEqual(['um, ', 'What needs me today?', 'and Uber']);
  });

  it('joins the pieces of one utterance and starts a new line for the other speaker', () => {
    const state = play([
      { type: 'ready' },
      { type: 'transcript', role: 'user', text: 'What needs ' },
      { type: 'transcript', role: 'user', text: 'me today?' },
      { type: 'transcript', role: 'alfred', text: 'Three ' },
      { type: 'transcript', role: 'alfred', text: 'things.' },
    ]);
    expect(state.lines.map((line) => [line.role, line.text])).toEqual([
      ['user', 'What needs me today?'],
      ['alfred', 'Three things.'],
    ]);
    expect(state.phase).toBe('speaking');
  });

  it('closes a line at the end of a turn, so the same speaker starts a new one', () => {
    const state = play([
      { type: 'transcript', role: 'alfred', text: 'Morning.' },
      { type: 'turn_complete' },
      { type: 'transcript', role: 'alfred', text: 'Still there?' },
    ]);
    expect(state.lines.map((line) => line.text)).toEqual(['Morning.', 'Still there?']);
    expect(new Set(state.lines.map((line) => line.id)).size).toBe(2);
  });

  it('says what Alfred is doing while a tool runs', () => {
    const state = play([{ type: 'tool', name: 'whats_waiting', state: 'running' }]);
    expect([state.phase, state.working]).toEqual(['working', 'Checking what is waiting']);
    expect(play([{ type: 'tool', name: 'something_new', state: 'running' }]).working).toBe('Working');
  });

  it('keeps the brief, the finding and the draft from tool results', () => {
    const state = play([
      done('whats_waiting', { waiting: 4, items: [{ ref: 'bundle:1', title: 'Uber', customer: 'Uber', priority: 'high' }] }),
      done('answer', { ref: 'bundle:1', customer: 'Uber', ran: { diagnosis: 'Tickets are up.', findings: ['Replies slowed.'] } }),
      done('answer', { ref: 'bundle:1', ran: { drafted: DRAFT } }),
    ]);
    expect(state.brief).toEqual({ waiting: 4, items: [{ ref: 'bundle:1', title: 'Uber', customer: 'Uber', priority: 'high' }] });
    expect(state.finding).toEqual({ customer: 'Uber', diagnosis: 'Tickets are up.', findings: ['Replies slowed.'] });
    expect(state.draft).toEqual(DRAFT);
    expect(state.done).toBe('Draft written');
  });

  it('holds what needs a second Yes until it is confirmed', () => {
    const held = play([done('answer', { needs_confirmation: true, ref: 'bundle:1', will: 'Send an email', draft: DRAFT })]);
    expect(held.pending).toEqual({ ref: 'bundle:1', will: 'Send an email' });
    // A refused confirm keeps it waiting.
    expect(reduce(held, done('confirm', { confirmed: false, error: 'I did not hear "confirm".' })).pending).toEqual(held.pending);
    const sent = reduce(held, done('confirm', { confirmed: true, ran: { sent_to: 'Ann Lee' } }));
    expect([sent.pending, sent.draft, sent.done]).toEqual([null, null, 'Sent to Ann Lee']);
  });

  it('asks again after a draft is changed, and shows the new words', () => {
    const held = play([done('answer', { needs_confirmation: true, ref: 'bundle:1', draft: DRAFT })]);
    const changed = reduce(held, done('change_draft', { changed: true, ref: 'bundle:1', draft: { ...DRAFT, body: 'Short.' } }));
    expect(changed.pending).toBeNull();
    expect(changed.draft?.body).toBe('Short.');
  });

  it('leaves the screen as it was when a tool refuses', () => {
    const before = play([done('answer', { ref: 'bundle:1', draft: DRAFT })]);
    expect(reduce(before, done('answer', { error: 'Answer yes or no.' }))).toEqual(before);
  });

  it('clears the draft and what was waiting when the person says not now', () => {
    const held = play([done('answer', { needs_confirmation: true, ref: 'bundle:1', draft: DRAFT })]);
    const stopped = reduce(held, done('answer', { stopped: true, ref: 'bundle:1' }));
    expect([stopped.pending, stopped.draft, stopped.done]).toEqual([null, null, 'Stopped']);
  });

  it('listens again when Alfred is spoken over', () => {
    const state = play([{ type: 'transcript', role: 'alfred', text: 'Three things' }, { type: 'interrupted' }]);
    expect([state.phase, state.open]).toEqual(['listening', false]);
  });

  it('ends with the reason, and ignores anything after', () => {
    const state = play([{ type: 'error', detail: 'This voice session reached its time limit.' }, { type: 'transcript', role: 'alfred', text: 'late' }]);
    expect([state.phase, state.error, state.lines.length]).toEqual(['ended', 'This voice session reached its time limit.', 0]);
    expect(ended(state, 'other').error).toBe('This voice session reached its time limit.');
    expect(ended(START).phase).toBe('ended');
  });
});
