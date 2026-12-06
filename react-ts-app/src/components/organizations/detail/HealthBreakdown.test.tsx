import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { Customer, HealthComponent } from '../../../features/customers/customersSlice';
import { HealthBreakdown } from './HealthBreakdown';

/**
 * The rubric line on a record (FD-8, FD-9).
 *
 * The whole point is that "why is this 6.2" has an answer naming something
 * the reader can open — so the three things worth holding are that it is
 * there, that it links only for someone who could act on it, and that a null
 * renders *nothing* rather than a line of text on every record in the product
 * telling nobody anything.
 */

const component = (over: Partial<HealthComponent> & { key: string }): HealthComponent => ({
  label: over.key,
  weight: '4.0',
  points: '3.0',
  ratio: 0.75,
  available: true,
  ...over,
});

function customer(over: Partial<Customer> = {}): Customer {
  return {
    id: 1,
    name: 'Initech',
    health_score: '6.2',
    health_breakdown: [component({ key: 'customer_touch', label: 'Customer Touch' })],
    health_score_is_overridden: false,
    health_rubric: { id: 7, name: 'Enterprise', version: 3 },
    ...over,
  } as unknown as Customer;
}

function renderBreakdown(record: Customer, canEditRubric = true) {
  // No Provider: this component takes what it renders as props, so a panel of
  // text does not need a store to show up in a test.
  render(
    <MemoryRouter>
      <HealthBreakdown id="health" customer={record} error={null} canEditRubric={canEditRubric} />
    </MemoryRouter>,
  );
}

describe('HealthBreakdown: which scorecard produced it', () => {
  it('names the scorecard and its version', () => {
    renderBreakdown(customer());
    expect(screen.getByText('Scored by Enterprise, version 3')).toBeInTheDocument();
  });

  it('links it for someone who can change it (FD-8)', () => {
    renderBreakdown(customer(), true);
    expect(screen.getByRole('link', { name: 'Scored by Enterprise, version 3' })).toHaveAttribute(
      'href',
      '/settings/health/organizations/7',
    );
  });

  it('is plain text for a member who cannot, rather than a link that would refuse them', () => {
    renderBreakdown(customer(), false);
    expect(screen.getByText('Scored by Enterprise, version 3')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Scored by/ })).not.toBeInTheDocument();
  });

  it('renders nothing when no scorecard produced it (FD-9)', () => {
    // A workspace with none published, or a score from before this existed.
    renderBreakdown(customer({ health_rubric: null }));
    expect(screen.queryByText(/Scored by/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Unknown/)).not.toBeInTheDocument();
  });

  it('renders nothing when the backend is older and omits the field entirely', () => {
    const rest = { ...customer() };
    delete rest.health_rubric;
    renderBreakdown(rest as Customer);
    expect(screen.queryByText(/Scored by/)).not.toBeInTheDocument();
  });

  it('renders nothing for a score somebody set by hand', () => {
    // The backend sends null for an override, and the record still says so in
    // its own sentence above — naming a scorecard here would contradict it.
    renderBreakdown(customer({ health_score_is_overridden: true, health_rubric: null }));
    expect(screen.queryByText(/Scored by/)).not.toBeInTheDocument();
    expect(screen.getByText(/This score was set by hand/)).toBeInTheDocument();
  });

  it('takes component labels from the response, so a renamed entry never rewrites history', () => {
    renderBreakdown(
      customer({
        health_breakdown: [component({ key: 'ai_pulse', label: 'Model Pulse' })],
      }),
    );
    expect(screen.getByText('Model Pulse')).toBeInTheDocument();
  });

  it('shows whatever components the scorecard has, not a fixed five', () => {
    renderBreakdown(
      customer({
        health_breakdown: [
          component({ key: 'nps', label: 'NPS' }),
          component({ key: 'csat', label: 'CSAT' }),
        ],
      }),
    );
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
  });
});
