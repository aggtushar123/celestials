import type { CurrencyCode } from '../../../features/auth/authSlice';
import type { AccountPortfolioRow } from '../../../features/accounts/portfolioTypes';
import type { Account } from '../../../features/customers/customersSlice';
import { formatCompactMoney } from '../../../features/customers/formatters';
import type { PanelKey } from '../../../features/organizations/portfolioFields';
import { DetailTiles } from '../../organizations/detail/HeaderTiles';
import { BreakdownPanel, HealthComponents } from '../../organizations/detail/HealthBreakdown';
import { AccountPulseBreakdown } from './AccountPulseBreakdown';

/** The account page's four tiles (spec 2026-09-29 §2.3): ARR in the
 *  workspace's currency, Renewal to the Commercial panel (where an account's
 *  renewal date lives), Health opening what the score is made of.
 *
 *  What Health opens depends on whether anything computed the score. Once the
 *  workspace has published an Account scorecard (health rubric delivery 2) it
 *  is the scorecard's components, the same panel an Organization shows. Until
 *  then the stored score has no components, so the tile opens the account
 *  pulse, the per-signal view an account has always had. */
export function AccountTiles({
  row,
  currency,
  account,
  accountError,
  onJump,
  canEditRubric = false,
}: {
  row: AccountPortfolioRow;
  currency: CurrencyCode;
  /** GET /accounts/<id>/; null while it loads or when it failed. */
  account: Account | null;
  accountError: string | null;
  onJump: (panel: PanelKey) => void;
  /** Whether "Scored by" links to the scorecard (see HealthBreakdown). */
  canEditRubric?: boolean;
}) {
  const arr = row.arr == null ? '—' : formatCompactMoney(row.arr, currency);
  // The account itself when a scorecard has scored it, else null.
  const scored = account && (account.health_breakdown?.length ?? 0) > 0 ? account : null;
  return (
    <DetailTiles
      row={row}
      arr={arr}
      arrNote={`Annual, in ${currency}`}
      renewalPanel="commercial"
      breakdownWord={scored ? 'breakdown' : 'account pulse'}
      breakdown={(id) =>
        scored ? (
          <BreakdownPanel id={id} label="Health breakdown" error={accountError}>
            <HealthComponents record={scored} rubricBase="/settings/health/accounts" canEditRubric={canEditRubric} />
          </BreakdownPanel>
        ) : (
          <AccountPulseBreakdown id={id} pulse={account?.account_pulse ?? null} error={accountError} />
        )
      }
      onJump={onJump}
    />
  );
}
