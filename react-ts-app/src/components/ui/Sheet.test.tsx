import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { Sheet } from './Sheet';

/**
 * A panel over the page is mostly behaviour, and all of it is the kind that
 * looks fine by eye while being unusable by keyboard. So each claim in the
 * component's docstring has a test: the dialog role and its label, focus in
 * and back out, Tab staying inside, Escape stopping at this sheet, the page
 * behind not scrolling, and the scrim.
 */

function Harness({ busy = false }: { busy?: boolean } = {}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open the sheet
      </button>
      <button type="button">Something else on the page</button>
      {open ? (
        <Sheet
          title="Preview changes"
          description="What publishing would do."
          busy={busy}
          onClose={() => setOpen(false)}
          footer={<button type="button">Publish</button>}
        >
          <button type="button">Inside the sheet</button>
        </Sheet>
      ) : null}
    </>
  );
}

const open = async () => {
  await userEvent.click(screen.getByRole('button', { name: 'Open the sheet' }));
  return screen.getByRole('dialog');
};

describe('Sheet', () => {
  it('is a modal dialog named by its own heading', async () => {
    render(<Harness />);
    const dialog = await open();
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveAccessibleName('Preview changes');
    expect(dialog).toHaveAccessibleDescription('What publishing would do.');
  });

  it('moves focus into itself on open', async () => {
    render(<Harness />);
    await open();
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
  });

  it('gives focus back to whatever opened it', async () => {
    render(<Harness />);
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.getByRole('button', { name: 'Open the sheet' })).toHaveFocus();
  });

  it('keeps Tab inside, so the page behind cannot be reached by keyboard', async () => {
    render(<Harness />);
    await open();
    const inside = ['Close', 'Inside the sheet', 'Publish'];
    for (const name of [...inside.slice(1), inside[0]]) {
      await userEvent.tab();
      expect(screen.getByRole('button', { name })).toHaveFocus();
    }
  });

  it('wraps backwards too', async () => {
    render(<Harness />);
    await open();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole('button', { name: 'Publish' })).toHaveFocus();
  });

  it('closes on Escape', async () => {
    render(<Harness />);
    await open();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('stops Escape here, so a dialog underneath does not close too', async () => {
    const outer = vi.fn();
    render(
      <div onKeyDown={outer}>
        <Harness />
      </div>,
    );
    await open();
    await userEvent.keyboard('{Escape}');
    expect(outer).not.toHaveBeenCalled();
  });

  it('closes when the scrim is clicked', async () => {
    render(<Harness />);
    const dialog = await open();
    const scrim = dialog.parentElement as HTMLElement;
    await userEvent.click(scrim);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('does not close when the panel itself is clicked', async () => {
    render(<Harness />);
    await open();
    await userEvent.click(screen.getByText('Preview changes'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('stops the page behind it scrolling, and puts it back afterwards', async () => {
    render(<Harness />);
    expect(document.body.style.overflow).toBe('');
    await open();
    expect(document.body.style.overflow).toBe('hidden');
    await userEvent.keyboard('{Escape}');
    expect(document.body.style.overflow).toBe('');
  });

  it('holds itself open while busy: neither Escape nor the scrim closes it', async () => {
    render(<Harness busy />);
    const dialog = await open();
    expect(dialog).toHaveAttribute('aria-busy', 'true');
    await userEvent.keyboard('{Escape}');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await userEvent.click(dialog.parentElement as HTMLElement);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('still closes from its own Close while busy, so it cannot trap anyone', async () => {
    // The scrim and Escape are the accidental ways out; the button is the
    // deliberate one, and a request that never settles must not mean a panel
    // nobody can leave.
    render(<Harness busy />);
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('renders outside the tree that opened it, so a card cannot clip it', async () => {
    render(
      <div data-testid="clipping" style={{ overflow: 'hidden' }}>
        <Harness />
      </div>,
    );
    const dialog = await open();
    expect(screen.getByTestId('clipping')).not.toContainElement(dialog);
    expect(document.body).toContainElement(dialog);
  });

  it('renders a footer only when given one', async () => {
    const { unmount } = render(<Harness />);
    await open();
    expect(screen.getByRole('button', { name: 'Publish' })).toBeInTheDocument();
    unmount();

    render(
      <Sheet title="No footer" onClose={() => {}}>
        <p>Body</p>
      </Sheet>,
    );
    expect(screen.queryByRole('button', { name: 'Publish' })).not.toBeInTheDocument();
    expect(screen.getByRole('dialog')).toHaveAccessibleName('No footer');
  });

  it('has no description when none is given, rather than an empty one', () => {
    render(
      <Sheet title="Bare" onClose={() => {}}>
        <p>Body</p>
      </Sheet>,
    );
    expect(screen.getByRole('dialog')).not.toHaveAttribute('aria-describedby');
  });
});
