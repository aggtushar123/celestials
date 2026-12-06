import { useId } from 'react';
import { GUIDED } from '../../features/agents/guidedText';
import { Card, FIELD_ERROR, INPUT, INVALID, TYPE } from '../ui';
import type { Guided } from './useGuided';

/** The written email, as it will go: who to, from, the subject and the body with its line breaks. */
export function EmailCard({ to, from, subject, body }: { to: string; from: string; subject: string; body: string }) {
  return (
    <Card as="article" pad="none" aria-label={subject || GUIDED.DRAFT_IS_READY}>
      <dl className={`flex flex-col gap-1 border-b border-line-subtle px-4 py-3 ${TYPE.meta}`}>
        {[
          [GUIDED.TO, to],
          [GUIDED.FROM, from],
        ].map(([label, value]) =>
          value ? (
            <div key={label} className="flex min-w-0 gap-2">
              <dt className="w-12 shrink-0">{label}</dt>
              <dd className="min-w-0 break-words text-ink">{value}</dd>
            </div>
          ) : null,
        )}
      </dl>
      <div className="flex flex-col gap-2 px-4 py-3">
        {subject ? <p className={`${TYPE.body} break-words font-semibold`}>{subject}</p> : null}
        <p data-part="email-body" className={`${TYPE.body} max-w-[68ch] whitespace-pre-line break-words`}>
          {body}
        </p>
      </div>
    </Card>
  );
}

/** Edit: the send step's fields, To, Subject and Message, each with its error below it. */
export function EmailEditor({ guided }: { guided: Guided }) {
  const base = useId();
  const keys = guided.next?.editable ?? [];
  const field = (key: 'to' | 'subject' | 'body', label: string) => {
    if (!keys.includes(key)) return null;
    const id = `${base}-${key}`;
    const error = guided.fieldErrors[key];
    const props = {
      id,
      value: guided.email[key],
      'aria-invalid': Boolean(error),
      'aria-describedby': error ? `${id}-error` : undefined,
      onChange: (event: { target: { value: string } }) => guided.setEmail((prev) => ({ ...prev, [key]: event.target.value })),
    };
    return (
      <div className="flex flex-col gap-1">
        <label htmlFor={id} className={TYPE.label}>
          {label}
        </label>
        {key === 'body' ? <textarea {...props} rows={8} className={`${INPUT} ${INVALID} min-h-40 py-2`} /> : <input {...props} type={key === 'to' ? 'email' : 'text'} className={`${INPUT} ${INVALID}`} />}
        {error ? (
          <p id={`${id}-error`} role="alert" className={FIELD_ERROR}>
            {error}
          </p>
        ) : null}
      </div>
    );
  };
  return (
    <Card as="article" aria-label={GUIDED.EDIT}>
      <div className="flex flex-col gap-3">
        <p className={TYPE.meta}>{GUIDED.EDITING}</p>
        {field('to', GUIDED.TO)}
        {field('subject', GUIDED.SUBJECT)}
        {field('body', GUIDED.BODY)}
      </div>
    </Card>
  );
}
