import { useId, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Download } from 'lucide-react';
import type { OnePager } from '../../features/agents/agentTypes';
import { ONE_PAGER, arrValue, closedText, dealText, downloadOnePager, healthValue, pageTitle, renewalValue, seatsValue, ticketText } from '../../features/agents/onePager';
import { reasonText } from '../../features/agents/portfolioDeck';
import { dealRecordPath } from '../../features/agents/salesReport';
import { BUTTON, Card, FOCUS, FORM_ALERT, INLINE_TARGET, PRIMARY, TYPE, Tile, tileRow } from '../ui';
import { AgentBubble } from './GuidedParts';
import { useEnter } from './useEnter';

/** The guided `report.onepager` result (meeting one pager, 2026-10-19): the
 *  agent says it is ready, then the customer's four figures, the summary, the
 *  talking points, tickets and deals, and risks, and Download (.pptx).
 *  `primary`: Download is the surface's one primary once nothing else is asked. */
export function OnePagerResult({ report, downloadUrl, fresh, primary }: { report: OnePager; downloadUrl: string | null; fresh: boolean; primary: boolean }) {
  const titleId = useId();
  const enter = useEnter(fresh);
  const down = report.health?.direction === 'down';
  return (
    <>
      <AgentBubble fresh={fresh} part="one-pager-ready">
        <p>{ONE_PAGER.READY}</p>
      </AgentBubble>
      <li data-part="one-pager" className={`@container flex min-w-0 flex-col gap-3 ${enter}`.trim()}>
        <h3 id={titleId} className={`${TYPE.title} break-words`}>
          <Link to={dealRecordPath(report.record)} className={`inline-flex items-center hover:underline ${INLINE_TARGET} ${FOCUS}`}>
            {pageTitle(report)}
          </Link>
        </h3>
        {report.empty ? null : (
          <div className={tileRow(4, 'container')}>
            <Tile label={ONE_PAGER.HEALTH} value={<span className={down ? 'text-danger' : undefined}>{healthValue(report)}</span>} />
            <Tile label={ONE_PAGER.ARR} value={arrValue(report)} />
            <Tile label={ONE_PAGER.RENEWAL} value={renewalValue(report)} />
            <Tile label={ONE_PAGER.SEATS} value={seatsValue(report)} />
          </div>
        )}
        <Card as="article" pad="none" aria-labelledby={titleId}>
          <div className="divide-y divide-line-subtle">
            {report.summary ? <p className={`max-w-[68ch] break-words px-4 py-3 ${TYPE.body}`}>{report.summary}</p> : null}
            {report.empty ? null : (
              <>
                <Section title={ONE_PAGER.TALKING_POINTS} lines={report.talking_points ?? []} empty="-" />
                <Section title={ONE_PAGER.TICKETS} lines={(report.tickets ?? []).map(ticketText)} empty={ONE_PAGER.NO_TICKETS} />
                <Section
                  title={ONE_PAGER.DEALS}
                  lines={[...(report.deals ?? []).map((d) => dealText(d, report.currency)), ...(report.closed ?? []).map(closedText)]}
                  empty={ONE_PAGER.NO_DEALS}
                />
                <Section title={ONE_PAGER.RISKS} lines={(report.risks ?? []).map(reasonText)} empty={ONE_PAGER.NO_RISKS} />
              </>
            )}
          </div>
        </Card>
        {downloadUrl ? <PageActions downloadUrl={downloadUrl} report={report} primary={primary} /> : null}
      </li>
    </>
  );
}

function Section({ title, lines, empty }: { title: string; lines: ReactNode[]; empty: string }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1 px-4 py-3">
      <h4 id={id} className={TYPE.label}>
        {title}
      </h4>
      {lines.length === 0 ? (
        <p className={TYPE.bodyMuted}>{empty}</p>
      ) : (
        <ul className={`flex list-disc flex-col gap-0.5 pl-5 ${TYPE.body}`}>
          {lines.map((line, index) => (
            <li key={index} className="break-words">
              {line}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Download one pager (.pptx), fetched with the session. */
function PageActions({ downloadUrl, report, primary }: { downloadUrl: string; report: OnePager; primary: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const download = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await downloadOnePager(downloadUrl, report);
    } catch {
      setError(ONE_PAGER.DOWNLOAD_FAILED);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-2">
      <div role="group" aria-label={ONE_PAGER.ACTIONS} className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => void download()} aria-disabled={busy || undefined} className={`${primary ? PRIMARY : BUTTON} flex-1 justify-center sm:flex-none`}>
          <Download className="h-4 w-4" aria-hidden="true" />
          {busy ? ONE_PAGER.DOWNLOADING : ONE_PAGER.DOWNLOAD}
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
