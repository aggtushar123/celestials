import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { Account } from '../../../features/customers/customersSlice';
import { pizzaEmeaRecord } from '../../../features/accounts/testAccountPage';
import { pizzaEmea } from '../../../features/accounts/testPortfolio';
import { AccountTiles } from './AccountTiles';

function renderTiles({ account = pizzaEmeaRecord as Account | null, accountError = null as string | null } = {}) {
  const onJump = vi.fn();
  render(<AccountTiles row={pizzaEmea} currency="USD" account={account} accountError={accountError} onJump={onJump} />);
  return onJump;
}

describe('AccountTiles (spec 2026-09-29 §2.3)', () => {
  it('shows the health score and its trend, ARR in the workspace currency, the runway and the pulse pair', () => {
    renderTiles();
    expect(within(screen.getByRole('button', { name: /^Health 4\.9, Average/ })).getByText('4.9')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /^Health falling from 6\.2 to 4\.9/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'ARR $69.6K. Show commercial details' })).toBeInTheDocument();
    expect(screen.getByText('Annual, in USD')).toBeInTheDocument();
    expect(within(screen.getByRole('button', { name: /^Renewal/ })).getByText('47d overdue')).toBeInTheDocument();
    expect(screen.getByText('9 Aug 2026')).toBeInTheDocument();
    expect(screen.getByText('AI 1 · CSM 3')).toBeInTheDocument();
    expect(screen.getByText(/pulses disagree/)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /^Pulse history/ })).toBeInTheDocument();
  });

  it('ARR and Renewal jump to Commercial, Pulse to the voice of the customer', async () => {
    const onJump = renderTiles();
    await userEvent.click(screen.getByRole('button', { name: /^ARR/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Renewal 47d overdue. Show the renewal timeline' }));
    await userEvent.click(screen.getByRole('button', { name: /^Pulse/ }));
    expect(onJump.mock.calls.map(([panel]) => panel)).toEqual(['commercial', 'commercial', 'voice']);
  });

  it('Health opens the account pulse, signal by signal', async () => {
    renderTiles();
    const health = screen.getByRole('button', { name: 'Health 4.9, Average. Show the account pulse' });
    expect(health).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(health);
    const pulse = screen.getByRole('region', { name: 'Account pulse' });
    expect(health).toHaveAttribute('aria-controls', pulse.id);
    expect(pulse).toHaveTextContent('Account pulse: At risk · 2.4 / 5');
    expect(within(pulse).getAllByRole('listitem')).toHaveLength(5);
    expect(within(pulse).getByText('AI pulse').closest('li')).toHaveTextContent('1.0/5 · Poor');
    expect(within(pulse).getByText('AI pulse').closest('li')).toHaveTextContent('High Risk');
    expect(within(pulse).getByText('CSM pulse').closest('li')).toHaveTextContent('3.0/5 · Average');
    expect(within(pulse).getByText('Open tickets').closest('li')).toHaveTextContent('No data');
    expect(pulse).toHaveTextContent('no Account scorecard has been published yet');
    await userEvent.click(screen.getByRole('button', { name: 'Health 4.9, Average. Hide the account pulse' }));
    expect(screen.queryByRole('region', { name: 'Account pulse' })).not.toBeInTheDocument();
  });

  it('shows the account pulse loading while the record reads', async () => {
    renderTiles({ account: null });
    await userEvent.click(screen.getByRole('button', { name: /^Health/ }));
    expect(screen.getByRole('status')).toHaveTextContent('Loading the account pulse');
  });

  it('shows the read\'s failure in place of the pulse', async () => {
    renderTiles({ account: null, accountError: 'Try later.' });
    await userEvent.click(screen.getByRole('button', { name: /^Health/ }));
    expect(within(screen.getByRole('region', { name: 'Account pulse' })).getByRole('alert')).toHaveTextContent('Try later.');
  });

  describe('once an Account scorecard has scored it (health rubric delivery 2)', () => {
    const scored: Account = {
      ...pizzaEmeaRecord,
      health_score_is_overridden: false,
      health_breakdown: [
        { key: 'ai_pulse', label: 'AI Pulse', weight: '2.0', points: '0.0', ratio: 0, available: true, imputed: false },
        { key: 'nps', label: 'NPS', weight: '2.0', points: '0.0', ratio: null, available: false, imputed: false },
      ],
      health_rubric: { id: 7, name: 'Alfred default', version: 2 },
    };

    function renderScored(canEditRubric: boolean) {
      render(
        <MemoryRouter>
          <AccountTiles row={pizzaEmea} currency="USD" account={scored} accountError={null} onJump={vi.fn()} canEditRubric={canEditRubric} />
        </MemoryRouter>,
      );
    }

    it('Health opens the scorecard breakdown instead of the pulse', async () => {
      renderScored(false);
      await userEvent.click(screen.getByRole('button', { name: 'Health 4.9, Average. Show the breakdown' }));
      const panel = screen.getByRole('region', { name: 'Health breakdown' });
      expect(within(panel).getByText('AI Pulse').closest('li')).toHaveTextContent('0.0/2.0');
      expect(within(panel).getByText('NPS').closest('li')).toHaveTextContent('No data');
      expect(panel).toHaveTextContent('Scored on the 1 components with data');
      // Read-only for someone who cannot edit scorecards: plain text, no link.
      expect(within(panel).getByText('Scored by Alfred default, version 2')).toBeInTheDocument();
      expect(within(panel).queryByRole('link')).not.toBeInTheDocument();
      expect(screen.queryByRole('region', { name: 'Account pulse' })).not.toBeInTheDocument();
    });

    it('links the scorecard to the Accounts tab for someone who can edit it', async () => {
      renderScored(true);
      await userEvent.click(screen.getByRole('button', { name: /^Health/ }));
      expect(screen.getByRole('link', { name: 'Scored by Alfred default, version 2' })).toHaveAttribute(
        'href',
        '/settings/health/accounts/7',
      );
    });
  });

  it('is a snapping strip on phones', () => {
    renderTiles();
    expect(screen.getByRole('button', { name: /^ARR/ }).parentElement!.parentElement).toHaveClass('snap-x', 'snap-mandatory', 'overflow-x-auto');
  });
});
