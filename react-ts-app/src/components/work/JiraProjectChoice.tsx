import { useId, useState, type FormEvent } from 'react';
import type { Bundle, BundleStep } from '../../features/agents/bundleTypes';
import { createJiraProject } from '../../features/agents/bundlesApi';
import { JIRA_PROJECT, isStaleCreate, keyOf, readCreateRefusal } from '../../features/agents/jiraProject';
import { BUTTON, CHECKBOX, CHOICE, CODE, FIELD_ERROR, FORM_ALERT, INPUT, INVALID, TYPE } from '../ui';

export interface JiraProjectChoiceProps {
  bundle: Bundle;
  step: BundleStep;
  /** 'panel': a radio choice into the draft (Run sends it). 'guided': each
   *  project is an answer that runs the step; the question is the bubble's. */
  mode: 'panel' | 'guided';
  /** Panel: the project chosen in the draft. */
  value?: string;
  onChoose: (key: string) => void;
  /** The project was made: the bundle as the server now has it. */
  onCreated: (bundle: Bundle) => void;
  /** 404: the bundle is gone for this reader. */
  onLost?: () => void;
  /** The create was refused because the step changed, or Jira may have made
   *  it: read the bundle again. */
  onStale?: () => void;
  /** A project is being made (guided: the answer bar holds meanwhile). */
  onBusy?: (busy: boolean) => void;
  /** An answer is on its way (guided). */
  held?: boolean;
  /** The step's project refused (Run, a save or a guided answer). */
  error?: string;
}

/** Jira project choice (2026-10-18): a jira.create step with no project
 *  asks which. The runner's projects are offered from the step's preview;
 *  with none, a reader who may make one is offered the suggested project. */
export function JiraProjectChoice({ bundle, step, mode, value = '', onChoose, onCreated, onLost, onStale, onBusy, held = false, error }: JiraProjectChoiceProps) {
  const id = useId();
  const jira = step.preview.jira;
  const choices = jira?.project_choices ?? [];
  if (!jira) return null;
  const refused = error ? (
    <p id={`${id}-error`} role="alert" className={FIELD_ERROR}>
      {error}
    </p>
  ) : null;
  if (choices.length > 0) {
    if (mode === 'guided')
      return (
        <div className="flex flex-col gap-2">
          <div role="group" aria-label={JIRA_PROJECT.CHOICES} aria-describedby={error ? `${id}-error` : undefined} className="flex flex-wrap gap-2">
            {choices.map((project) => (
              <button key={project.key} type="button" onClick={() => !held && onChoose(project.key)} aria-disabled={held || undefined} className={BUTTON}>
                {project.name}{' '}
                <span className={`${CODE} ${TYPE.meta}`}>{project.key}</span>
              </button>
            ))}
          </div>
          {refused}
        </div>
      );
    return (
      <div className="flex flex-col gap-1">
        <div role="radiogroup" aria-labelledby={`${id}-ask`} aria-invalid={Boolean(error) || undefined} aria-describedby={error ? `${id}-error` : undefined} className="flex flex-col">
          <p id={`${id}-ask`} className={TYPE.label}>
            {step.question || JIRA_PROJECT.ASK}
          </p>
          {choices.map((project) => (
            <label key={project.key} className={CHOICE}>
              <input type="radio" name={`${id}-project`} value={project.key} checked={value === project.key} onChange={() => onChoose(project.key)} className={CHECKBOX} />
              {project.name}{' '}
              <span className={`${CODE} ${TYPE.meta}`}>{project.key}</span>
            </label>
          ))}
        </div>
        {refused}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      {mode === 'panel' ? <p className={TYPE.label}>{step.question || JIRA_PROJECT.ASK}</p> : null}
      {jira.can_create_project ? (
        <CreateProject bundle={bundle} step={step} onCreated={onCreated} onLost={onLost} onStale={onStale} onBusy={onBusy} held={held} />
      ) : (
        <p className={TYPE.bodyMuted}>{JIRA_PROJECT.CANT_CREATE}</p>
      )}
      {refused}
    </div>
  );
}

const NAME_LIMIT = 80;
const KEY_RULE = /^[A-Z][A-Z0-9]{1,9}$/;

function CreateProject({
  bundle,
  step,
  onCreated,
  onLost,
  onStale,
  onBusy,
  held,
}: {
  bundle: Bundle;
  step: BundleStep;
  onCreated: (bundle: Bundle) => void;
  onLost?: () => void;
  onStale?: () => void;
  onBusy?: (busy: boolean) => void;
  held: boolean;
}) {
  const id = useId();
  const suggested = step.preview.jira?.suggested_project ?? null;
  const [name, setName] = useState(suggested?.name ?? '');
  const [key, setKey] = useState(suggested?.key ?? '');
  const [errors, setErrors] = useState<{ name?: string; key?: string }>({});
  const [form, setForm] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || held) return;
    const local: { name?: string; key?: string } = {};
    if (!name.trim() || name.trim().length > NAME_LIMIT) local.name = 'Name the project, up to 80 characters.';
    if (!KEY_RULE.test(key)) local.key = JIRA_PROJECT.KEY_HINT;
    setErrors(local);
    setForm(null);
    if (local.name || local.key) return;
    setBusy(true);
    onBusy?.(true);
    try {
      const answer = await createJiraProject(bundle.id, step.id, { name: name.trim(), key });
      onCreated(answer.bundle);
    } catch (err) {
      const read = readCreateRefusal(err);
      if (read.lost) {
        // The panel closes or says the bundle is gone; nothing more here.
        onLost?.();
        return;
      }
      setErrors(read.fields);
      setForm(read.form);
      if (isStaleCreate(err)) onStale?.();
    } finally {
      setBusy(false);
      onBusy?.(false);
    }
  }

  const field = (which: 'name' | 'key', label: string, input: { value: string; onChange: (text: string) => void; hint?: string }) => {
    const fid = `${id}-${which}`;
    const error = errors[which];
    const described = [input.hint ? `${fid}-hint` : '', error ? `${fid}-error` : ''].filter(Boolean).join(' ') || undefined;
    return (
      <div className="flex min-w-0 flex-col gap-1">
        <label htmlFor={fid} className={TYPE.label}>
          {label}
        </label>
        <input
          id={fid}
          type="text"
          value={input.value}
          maxLength={which === 'key' ? 10 : NAME_LIMIT}
          autoCapitalize={which === 'key' ? 'characters' : undefined}
          spellCheck={which === 'key' ? false : undefined}
          aria-invalid={Boolean(error)}
          aria-describedby={described}
          onChange={(event) => input.onChange(event.target.value)}
          className={`${INPUT} ${INVALID}`}
        />
        {input.hint && !error ? (
          <p id={`${fid}-hint`} className={TYPE.meta}>
            {input.hint}
          </p>
        ) : null}
        {error ? (
          <p id={`${fid}-error`} role="alert" className={FIELD_ERROR}>
            {error}
          </p>
        ) : null}
      </div>
    );
  };

  return (
    <form onSubmit={(event) => void submit(event)} noValidate aria-label={JIRA_PROJECT.CREATE} className="flex max-w-md flex-col gap-3">
      <p className={TYPE.bodyMuted}>{JIRA_PROJECT.NONE_YET}</p>
      {field('name', JIRA_PROJECT.NAME, { value: name, onChange: setName })}
      {field('key', JIRA_PROJECT.KEY, { value: key, onChange: (text) => setKey(keyOf(text)), hint: JIRA_PROJECT.KEY_HINT })}
      {form ? (
        <p role="alert" className={FORM_ALERT}>
          {form}
        </p>
      ) : null}
      <button type="submit" aria-disabled={busy || held || undefined} className={`${BUTTON} self-start`}>
        {busy ? JIRA_PROJECT.CREATING : JIRA_PROJECT.CREATE}
      </button>
    </form>
  );
}
