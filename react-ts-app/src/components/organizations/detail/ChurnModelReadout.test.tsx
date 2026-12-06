import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { Customer } from '../../../features/customers/customersSlice';
import { ChurnModelReadout } from './ChurnModelReadout';
import { HealthBreakdown } from './HealthBreakdown';

// A plain function, not vi.fn(): the failure case hands back a rejected
// promise, and CI failed that test with the rejection itself while the
// component catches it. Nothing but the component touches it this way.
const api = vi.hoisted(() => ({
  paths: [] as string[],
  answer: (): Promise<unknown> => Promise.resolve(null),
}));
vi.mock('../../../lib/apiClient', () => ({
  apiFetch: (path: string) => {
    api.paths.push(path);
    return api.answer();
  },
}));
const respond = (body: unknown) => {
  api.answer = () => Promise.resolve(body);
};

const prediction = {
  probability: 0.4231,
  as_of: '2026-11-30',
  scored_at: '2026-11-21T01:42:10Z',
  drivers: [
    { feature: 'tickets_90d', label: 'Tickets in the last 90 days', attribution: -0.21 },
    { feature: 'health_score', label: 'Health score', attribution: 0.1 },
  ],
  model: { roc_auc: 0.81, training_rows: 60, churned_rows: 20 },
};

beforeEach(() => {
  api.paths = [];
  respond(null);
});

describe('ChurnModelReadout', () => {
  it('shows the probability, drivers and where the model came from', async () => {
    respond({ customer_id: 3, prediction });
    render(<ChurnModelReadout customerId={3} />);

    const section = await screen.findByRole('region', { name: 'Churn model' });
    expect(api.paths).toEqual(['/churn-predictions/3/']);
    expect(section).toHaveTextContent('42% chance of churning in the next 90 days');
    expect(section).toHaveTextContent('Tickets in the last 90 days · raises risk');
    expect(section).toHaveTextContent('Health score · lowers risk');
    expect(section).toHaveTextContent('60 organization-months, 20 before a churn · AUC 0.81 · as of 30 Nov 2026');
  });

  it('renders nothing when the workspace has no model', async () => {
    respond({ customer_id: 3, prediction: null });
    const { container } = render(<ChurnModelReadout customerId={3} />);
    await waitFor(() => expect(api.paths).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when the request fails', async () => {
    api.answer = () => Promise.reject(new Error('boom'));
    const { container } = render(<ChurnModelReadout customerId={3} />);
    await waitFor(() => expect(api.paths).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
  });

  it('leaves out the AUC when the model could not measure it', async () => {
    respond({ customer_id: 3, prediction: { ...prediction, model: { ...prediction.model, roc_auc: null } } });
    render(<ChurnModelReadout customerId={3} />);
    const section = await screen.findByRole('region', { name: 'Churn model' });
    expect(section).not.toHaveTextContent('AUC');
  });
});

describe('HealthBreakdown with the churn model', () => {
  it('shows the readout under the components', async () => {
    respond({ customer_id: 1, prediction });
    const customer = {
      id: 1,
      name: 'Initech',
      health_breakdown: [],
      health_score_is_overridden: false,
      health_rubric: null,
    } as unknown as Customer;
    render(
      <MemoryRouter>
        <HealthBreakdown id="b" customer={customer} error={null}>
          <ChurnModelReadout customerId={customer.id} />
        </HealthBreakdown>
      </MemoryRouter>,
    );
    const panel = screen.getByRole('region', { name: 'Health breakdown' });
    expect(await screen.findByRole('region', { name: 'Churn model' })).toBeInTheDocument();
    expect(panel).toContainElement(screen.getByRole('region', { name: 'Churn model' }));
  });
});
