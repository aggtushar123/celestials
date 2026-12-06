import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { ICON_BUTTON, OVERLAY } from './styles';
import { TYPE } from './type';
import { trapTab } from '../../lib/focusTrap';

/**
 * A panel over the page: a side sheet from `sm`, a bottom sheet on a phone.
 *
 * The house had a modal dialog (`ConfirmDialog`, a small centred box for a
 * yes/no) and a menu, and nothing for "a surface of its own that does not
 * replace the page". A preview of what publishing a scorecard would do to the
 * book is that: too much to read in a dialog, and it has to sit beside the
 * weights it is a preview of rather than instead of them.
 *
 * **Behaviour, because a half-built overlay is an accessibility bug:**
 * `role="dialog"` with `aria-modal`, labelled by its own heading; focus moves
 * in on open and back to the opener on close; Tab stays inside; Escape closes
 * and stops there, so a sheet over a dialog does not close both; the page
 * behind it does not scroll; and the scrim closes it on click.
 *
 * **Motion** reuses `animate-slide-in-right` (180ms, `--ease-out`) rather than
 * adding a keyframe. It enters from the edge at every width — full-bleed on a
 * phone, so it still reads as coming in from the side — and leaves by
 * unmounting, the same as every other overlay here. An exit animation would
 * mean keeping a closing sheet mounted and a state machine to go with it, for
 * 180ms nobody is waiting on. The global `prefers-reduced-motion` override in
 * `index.css` already flattens the enter.
 *
 * It is a floating panel with a margin at every width rather than a flush
 * edge-to-edge drawer, so it keeps `rounded-xl` and needs no `rounded-none`
 * (which the house radius rule asks for a reason for).
 */
export function Sheet({
  title,
  description,
  footer,
  onClose,
  /** Held open while a request runs: Escape and the scrim stop closing it. */
  busy = false,
  children,
}: {
  title: string;
  description?: ReactNode;
  footer?: ReactNode;
  onClose: () => void;
  busy?: boolean;
  children: ReactNode;
}) {
  const titleId = useId();
  const descriptionId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    // The page behind must not scroll: a sheet is modal, and a wheel over the
    // scrim scrolling the list underneath is how an overlay stops feeling like
    // one. Restored exactly, not set to a literal, in case something else
    // (another sheet) already locked it.
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previous;
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      // Stopped here so a dialog or sheet underneath does not close too.
      event.preventDefault();
      event.stopPropagation();
      if (!busy) onClose();
    }
    if (event.key === 'Tab' && panelRef.current) trapTab(event.nativeEvent, panelRef.current);
  };

  const sheet = (
    <div
      data-part="sheet-scrim"
      className="fixed inset-0 z-[200] flex items-end bg-scrim sm:items-stretch sm:justify-end"
      onClick={() => {
        if (!busy) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        aria-busy={busy || undefined}
        onKeyDown={onKeyDown}
        onClick={(event) => event.stopPropagation()}
        className={`${OVERLAY} m-2 flex max-h-[85dvh] w-[calc(100%-1rem)] flex-col sm:h-[calc(100dvh-1rem)] sm:max-h-none sm:w-[min(34rem,calc(100vw-1rem))] motion-safe:animate-slide-in-right`}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line-subtle px-4 py-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <h2 id={titleId} className={TYPE.title}>
              {title}
            </h2>
            {description ? (
              <div id={descriptionId} className={`${TYPE.bodyMuted} max-w-[68ch]`}>
                {description}
              </div>
            ) : null}
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close"
            className={`${ICON_BUTTON} shrink-0`}
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        {/* The one scrolling region: the header and footer stay put, so a long
            movers table does not push the actions off the screen. */}
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer ? (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-subtle px-4 py-3">
            {footer}
          </div>
        ) : null}
      </div>
    </div>
  );

  // Portalled for the reason Menu is: the settings frame and its cards clip
  // their overflow, and a panel anchored to the viewport cannot live inside
  // one of them.
  return createPortal(sheet, document.body);
}
