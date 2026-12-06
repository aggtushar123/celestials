import { describe, expect, it } from 'vitest';
import { PLANNED, addressList, addressesOf, createdText, isPlannedCard } from './plannedText';
import { changedEmail, emailDraftOf } from './guidedText';
import { B_PLANNED } from './testGuided';

const [, jira, reply, slack] = B_PLANNED.steps;

describe('planned steps (guided diagnose demo D3)', () => {
  it('cards only the planned kinds', () => {
    expect([jira, reply, slack].map(isPlannedCard)).toEqual([true, true, true]);
    expect(isPlannedCard(B_PLANNED.steps[0])).toBe(false);
  });

  it('says what was made', () => {
    expect(createdText('KAN-12', 'Jesh Sanghvi')).toBe('Created KAN-12, assigned to Jesh Sanghvi.');
    expect(createdText('KAN-12', null)).toBe('Created KAN-12.');
    expect(PLANNED.NEW_EMAIL).toBe('Sent as a new email with the original quoted.');
  });

  it('reads and writes a list of addresses', () => {
    expect(addressesOf(['dana@example.org', 'ops@example.org'])).toBe('dana@example.org, ops@example.org');
    expect(addressList(' dana@example.org, ,ops@example.org ')).toEqual(['dana@example.org', 'ops@example.org']);
  });

  it("edits the reply's email with To as a list", () => {
    const draft = emailDraftOf(reply);
    expect(draft.to).toBe('dana@example.org');
    expect(changedEmail(reply, { ...draft, to: 'dana@example.org, ops@example.org' })).toEqual({ to: ['dana@example.org', 'ops@example.org'] });
    expect(changedEmail(reply, { ...draft, body: 'Hi Dana, new words.' })).toEqual({ body: 'Hi Dana, new words.' });
  });
});
