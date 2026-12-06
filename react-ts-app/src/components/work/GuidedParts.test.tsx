import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { DiagnoseFinding } from '../../features/agents/agentTypes';
import { FINDING_ICON, Finding } from './GuidedParts';

const NEWS: DiagnoseFinding = {
  text: 'It is in the news: Nimbus cut 200 jobs on 1 May.',
  source: { kind: 'news', label: 'News, reuters.com', url: 'https://news.example/nimbus' },
};

describe('a finding from the news scout', () => {
  it('has an icon of its own', () => {
    expect(FINDING_ICON.news).toBeDefined();
    expect(FINDING_ICON.news).not.toBe(FINDING_ICON.note);
  });

  it('shows the sentence and opens the page it rests on outside the app', () => {
    const { container } = render(
      <MemoryRouter>
        <ul>
          <Finding finding={NEWS} />
        </ul>
      </MemoryRouter>,
    );
    expect(screen.getByText(NEWS.text)).toBeInTheDocument();
    expect(container.querySelector('[data-source="news"]')).not.toBeNull();
    const link = screen.getByRole('link', { name: /News, reuters\.com/ });
    expect(link).toHaveAttribute('href', 'https://news.example/nimbus');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link.getAttribute('rel')).toContain('noopener');
  });
});
