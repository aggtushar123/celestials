import { afterEach, describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';
import { AlfredOrb } from './AlfredOrb';

describe('AlfredOrb', () => {
  const had = globalThis.IntersectionObserver;
  afterEach(() => {
    globalThis.IntersectionObserver = had;
  });

  it('shows the fallback where the orb cannot be drawn', () => {
    const { container } = render(<AlfredOrb doing="searching" fallback={<span data-part="typing" />} />);
    expect(container.querySelector('[data-part="typing"]')).not.toBeNull();
    expect(container.querySelector('[data-part="orb"]')).toBeNull();
  });

  it('shows nothing when there is no fallback', () => {
    const { container } = render(<AlfredOrb doing="working" />);
    expect(container).toBeEmptyDOMElement();
  });
});
