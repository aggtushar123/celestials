import { describe, expect, it } from 'vitest';
import { canDrawOrb, orbForStep } from './orbStates';

describe('orbForStep', () => {
  it('searches while diagnosing, composes while writing, connects while sending or filing', () => {
    expect(orbForStep('record.diagnose')).toBe('searching');
    expect(orbForStep('mail.compose')).toBe('composing');
    expect(orbForStep('slack.reply')).toBe('composing');
    expect(orbForStep('mail.send_draft')).toBe('connecting');
    expect(orbForStep('jira.create')).toBe('connecting');
    expect(orbForStep('report.sales')).toBe('weaving');
  });

  it('works on a kind it does not know and breathes while stopping', () => {
    expect(orbForStep('task.create')).toBe('working');
    expect(orbForStep(null)).toBe('breathing');
  });
});

describe('canDrawOrb', () => {
  it('is false where the page cannot watch what is on screen', () => {
    expect(canDrawOrb()).toBe(false);
  });
});
