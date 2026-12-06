// The voice screen's words, in one place.
import type { Phase } from './session';

export const VOICE = {
  OPEN: 'Talk to Alfred',
  TITLE: 'Talk to Alfred',
  INTRO: 'Ask what needs you, answer yes or no, and say "confirm" to send.',
  CONVERSATION: 'Conversation with Alfred',
  ALFRED: 'Alfred',
  YOU: 'You',
  BRIEF: 'Waiting on you',
  FINDING: 'What Alfred found',
  DRAFT: 'Draft',
  TO: 'To',
  SUBJECT: 'Subject',
  HIGH: 'High priority',
  CONFIRM: 'Confirm',
  CONFIRM_HINT: 'Nothing has been sent. Say "confirm" or press Confirm.',
  END: 'End',
  TYPE_LABEL: 'Type to Alfred',
  TYPE_PLACEHOLDER: 'Type instead of speaking',
  SEND: 'Send',
  ENDED: 'This conversation has ended.',
} as const;

export const PHASE: Record<Phase, string> = {
  connecting: 'Connecting',
  listening: 'Listening',
  working: 'Working',
  speaking: 'Alfred is speaking',
  ended: 'Ended',
};
