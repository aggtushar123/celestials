import { describe, expect, it } from 'vitest';
import { raisesRisk } from './churnPredictionApi';

const driver = (attribution: number) => ({ feature: 'tickets_90d', label: 'Tickets', attribution });

describe('raisesRisk', () => {
  it('reads the sign as-is when the model predicts churn', () => {
    expect(raisesRisk(driver(0.2), 0.7)).toBe(true);
    expect(raisesRisk(driver(-0.2), 0.7)).toBe(false);
  });

  it('flips the sign when the model predicts the organization stays', () => {
    expect(raisesRisk(driver(0.2), 0.2)).toBe(false);
    expect(raisesRisk(driver(-0.2), 0.2)).toBe(true);
  });
});
