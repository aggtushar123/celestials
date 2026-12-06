import { useId, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Download } from 'lucide-react';
import type { PortfolioBrief, PortfolioReason, PortfolioRecord } from '../../features/agents/agentTypes';
import { formatDate } from '../../features/customers/formatters';
import { PORTFOLIO, downloadPortfolioDeck, healthText, improvedText, reasonText, renewsInText } from '../../features/agents/portfolioDeck';
import { dealRecordPath, moreText, reportMoney } from '../../features/agents/salesReport';
import { BUTTON, Card, FOCUS, FORM_ALERT, INLINE_TARGET, MetaParts, NUM, PRIMARY, TYPE, Tile, tileRow } from '../ui';
import { AgentBubble } from './GuidedParts';
import { useEnter } from './useEnter';

const RECORD_LINK = `inline-flex items-center self-start font-semibold text-ink hover:underline ${INLINE_TARGET} ${FOCUS}`;

/** Rows shown per list before "+N more"; the deck holds them all. */
const LIST_CAP = 4;

/** The guided `report.portfolio` result (portfolio review deck, 2026-10-18):
 *  the agent says the deck is ready, then the brief's headline figures, its
 *  summary, the accounts that need attention and the next renewals, each with
 *  its reasons and their sources, and Download deck (.pptx). `primary`:
 *  Download is the surface's one primary once nothing else is asked. */
export function PortfolioDeckResult({ report, downloadUrl, fresh, primary }: { report: PortfolioBrief; downloadUrl: string | null; fresh: boolean; primary: boolean }) {
  const titleId = useId();
  const enter = useEnter(fresh);
  const t = report.totals;
  const money = (amount: string | null) => (amount === null ? '-' : reportMoney(amount, report.currency));
  return (
    <>
      <AgentBubble fresh={fresh} part="portfolio-deck-ready">
        <p>{PORTFOLIO.READY}</p>
      </AgentBubble>
      <li data-part="portfolio-deck" className={`@container flex min-w-0 flex-col gap-3 ${enter}`.trim()}>
        <h3 id={titleId} className={`${TYPE.title} break-words`}>
          {report.title}
        </h3>
        <div className={tileRow(4, 'container')}>
          <Tile label={PORTFOLIO.HEALTH_FELL} value={t.declined} meta={improvedText(t.improved)} />
          <Tile label={PORTFOLIO.RENEWALS} value={t.renewals_count} meta={<span className={NUM}>{money(t.renewals_arr)}</span>} />
          <Tile label={PORTFOLIO.AT_RISK} value={t.renewals_at_risk} meta={PORTFOLIO.NOT_GOOD} />
          <Tile label={PORTFOLIO.WON_LOST} value={`${t.won_count} / ${t.lost_count}`} meta={<span className={NUM}>{money(t.won_amount)}</span>} />
        </div>
        <Card as="article" pad="none" aria-labelledby={titleId}>
          <div className="divide-y divide-line-subtle">
            {report.summary ? <p className={`max-w-[68ch] break-words px-4 py-3 ${TYPE.body}`}>{report.summary}</p> : null}
            <Section title={PORTFOLIO.ATTENTION} total={t.attention_count} count={report.attention.length}>
              {report.attention.slice(0, LIST_CAP).map((row) => (
                <Row key={`${row.record.type}-${row.record.id}`} record={row.record} side={money(row.arr)} reasons={row.reasons} />
              ))}
            </Section>
            <Section title={PORTFOLIO.RENEWALS_LIST} total={t.renewals_count} count={report.renewals.length}>
              {report.renewals.slice(0, LIST_CAP).map((row) => (
                <Row
                  key={`${row.record.type}-${row.record.id}`}
                  record={row.record}
                  side={money(row.arr)}
                  meta={[renewsInText(row.days), formatDate(row.renews_on), row.health ? healthText(row.health) : null]}
                  reasons={row.reasons}
                />
              ))}
            </Section>
          </div>
        </Card>
        {downloadUrl ? <DeckActions downloadUrl={downloadUrl} day={report.back.to} primary={primary} /> : null}
      </li>
    </>
  );
}

function Section({ title, total, count, children }: { title: string; total: number; count: number; children: ReactNode }) {
  const id = useId();
  const more = Math.max(0, Math.max(total, count) - Math.min(count, LIST_CAP));
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1 px-4 py-3">
      <h4 id={id} className={TYPE.label}>
        {title}
      </h4>
      {count === 0 ? <p className={TYPE.bodyMuted}>{PORTFOLIO.NONE}</p> : <ul className="flex flex-col divide-y divide-line-subtle">{children}</ul>}
      {more > 0 ? <p className={`${TYPE.meta} ${NUM}`}>{moreText(more)}</p> : null}
    </section>
  );
}

function Row({ record, side, meta, reasons }: { record: PortfolioRecord; side: string; meta?: ReactNode[]; reasons: PortfolioReason[] }) {
  return (
    <li className="flex min-w-0 items-start justify-between gap-3 py-2">
      <div className="flex min-w-0 flex-col gap-0.5">
        <Link to={dealRecordPath(record)} className={`${TYPE.body} ${RECORD_LINK}`}>
          {record.name}
        </Link>
        {meta ? (
          <p className={`${TYPE.meta} ${NUM}`}>
            <MetaParts parts={meta} />
          </p>
        ) : null}
        {reasons.length > 0 ? (
          <ul className={`flex flex-col ${TYPE.meta}`}>
            {reasons.map((reason, index) => (
              <li key={`${index}-${reason.text}`} className="break-words">
                {reasonText(reason)}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      <span className={`shrink-0 ${TYPE.body} ${NUM}`}>{side}</span>
    </li>
  );
}

/** Download deck (.pptx), fetched with the session. */
function DeckActions({ downloadUrl, day, primary }: { downloadUrl: string; day: string; primary: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const download = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await downloadPortfolioDeck(downloadUrl, day);
    } catch {
      setError(PORTFOLIO.DOWNLOAD_FAILED);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-2">
      <div role="group" aria-label={PORTFOLIO.ACTIONS} className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => void download()} aria-disabled={busy || undefined} className={`${primary ? PRIMARY : BUTTON} flex-1 justify-center sm:flex-none`}>
          <Download className="h-4 w-4" aria-hidden="true" />
          {busy ? PORTFOLIO.DOWNLOADING : PORTFOLIO.DOWNLOAD}
        </button>
      </div>
      {error ? (
        <p role="alert" className={FORM_ALERT}>
          {error}
        </p>
      ) : null}
    </div>
  );
}
