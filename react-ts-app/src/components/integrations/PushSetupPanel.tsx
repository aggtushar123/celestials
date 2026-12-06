import { useEffect, useRef, useState } from 'react';
import { Copy } from 'lucide-react';
import { useAppDispatch } from '../../hooks';
import { BUTTON, CODE, DANGER, FOCUS, FORM_ALERT, PRIMARY, QUIET, TYPE } from '../ui';
import { disableConnectorPush, enableConnectorPush, type Connector, type PushSetup } from '../../features/connectors/connectorsSlice';
import { PUSH, pushState } from '../../features/connectors/connectionsText';
import { formatDate } from '../../features/customers/formatters';

/**
 * "Instant updates" for a ticket source (live health, delivery 4): the
 * source calls Alfred when a ticket changes, and Alfred syncs at once.
 *
 * Turning it on mints a secret that the backend returns once. It is held in
 * this component's state only, never in the store, and is gone when the
 * panel closes; the way to see one again is to replace it.
 */
export function PushSetupPanel({ connector, onDone }: { connector: Connector; onDone: () => void }) {
  const dispatch = useAppDispatch();
  const [setup, setSetup] = useState<PushSetup | null>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  // Text only, never the secret.
  const [news, setNews] = useState('');
  const headingRef = useRef<HTMLHeadingElement>(null);
  const copyTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(copyTimer.current), []);
  useEffect(() => {
    headingRef.current?.focus();
  }, [setup]);

  const enabled = Boolean(connector.push?.enabled);

  async function turnOn() {
    if (busy) return;
    setBusy(true);
    setRefused(null);
    const result = await dispatch(enableConnectorPush(connector.id));
    setBusy(false);
    if (enableConnectorPush.fulfilled.match(result)) {
      setSetup(result.payload);
      setNews('Secret generated. It is shown once.');
    } else setRefused(result.payload ?? 'Could not turn on instant updates.');
  }

  async function turnOff() {
    if (busy) return;
    setBusy(true);
    setRefused(null);
    const result = await dispatch(disableConnectorPush(connector.id));
    setBusy(false);
    if (disableConnectorPush.fulfilled.match(result)) onDone();
    else setRefused(result.payload ?? 'Could not turn off instant updates.');
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setNews('Copied.');
      window.clearTimeout(copyTimer.current);
      copyTimer.current = window.setTimeout(() => {
        setCopied(false);
        setNews('');
      }, 1500);
    } catch {
      setCopied(false);
    }
  }

  const status = (
    <p role="status" className="sr-only">
      {news}
    </p>
  );
  const alert = refused ? (
    <p role="alert" className={FORM_ALERT}>
      {refused}
    </p>
  ) : null;

  if (setup) {
    return (
      <section aria-label={`${PUSH.MENU} for ${connector.name}`} className="flex flex-col gap-2">
        {status}
        <h3 ref={headingRef} tabIndex={-1} className={`${TYPE.body} font-semibold ${FOCUS}`}>
          {PUSH.URL_HEADING}
        </h3>
        <code aria-label="Webhook address" className={`select-all break-all rounded-lg bg-subtle px-3 py-2 ${TYPE.body} ${CODE}`}>
          {setup.url}
        </code>
        <p className={`${TYPE.body} font-semibold`}>{PUSH.SECRET_NOTE}</p>
        <div className="flex items-center gap-2">
          <code aria-label="Webhook secret" className={`flex-1 select-all break-all rounded-lg bg-subtle px-3 py-2 ${TYPE.body} ${CODE}`}>
            {setup.token}
          </code>
          <button type="button" onClick={() => void copy(setup.token)} className={BUTTON}>
            <Copy className="h-4 w-4" aria-hidden="true" />
            {copied ? 'Copied' : 'Copy secret'}
          </button>
        </div>
        <p className={TYPE.meta}>
          {PUSH.STEPS} {PUSH.SAFETY}
        </p>
        <button type="button" onClick={onDone} className={`self-start ${BUTTON}`}>
          Done
        </button>
      </section>
    );
  }

  return (
    <section aria-label={`${PUSH.MENU} for ${connector.name}`} className="flex flex-col gap-3">
      {status}
      <h3 ref={headingRef} tabIndex={-1} className={`${TYPE.body} font-semibold ${FOCUS}`}>
        {PUSH.MENU}
      </h3>
      <p className={`${TYPE.bodyMuted} max-w-[72ch]`}>
        {enabled ? `${pushState(connector.push?.last_push_at ?? null, formatDate)} ${PUSH.SAFETY}` : PUSH.INTRO}
      </p>
      {enabled ? <p className={`${TYPE.meta} max-w-[72ch]`}>{PUSH.REPLACE_NOTE}</p> : null}
      {alert}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <button type="button" onClick={onDone} className={QUIET}>
          Close
        </button>
        {enabled ? (
          <>
            <button type="button" onClick={() => void turnOff()} aria-disabled={busy || undefined} className={DANGER}>
              {PUSH.TURN_OFF}
            </button>
            <button type="button" onClick={() => void turnOn()} aria-disabled={busy || undefined} className={BUTTON}>
              {PUSH.REPLACE}
            </button>
          </>
        ) : (
          <button type="button" onClick={() => void turnOn()} aria-disabled={busy || undefined} className={PRIMARY}>
            {busy ? 'Turning on…' : PUSH.TURN_ON}
          </button>
        )}
      </div>
    </section>
  );
}
