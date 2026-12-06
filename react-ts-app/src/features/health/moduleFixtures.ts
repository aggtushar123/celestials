import type { ModuleCatalogue, ModuleSettings } from './rubricTypes';

/** The module catalogue as `GET /health/catalogue/` sends it, cut to what
 *  the tests need: Jira connected, Zendesk and Slack not. */
export const JIRA_TICKETS: ModuleSettings = {
  name: 'Jira: tickets opened',
  source: 'jira',
  kind: 'ticket',
  measure: 'count',
  window_days: 30,
  bad_at: 10,
  good_at: 0,
};

export const MODULE_CATALOGUE: ModuleCatalogue = {
  key_prefix: 'signal:',
  horizon_days: 90,
  name_max: 80,
  sources: [
    { value: '', label: 'Any source', connected: true },
    { value: 'jira', label: 'Jira', connected: true },
    { value: 'zendesk', label: 'Zendesk', connected: false },
    { value: 'slack', label: 'Slack', connected: false },
  ],
  kinds: [
    { value: '', label: 'Anything' },
    { value: 'email', label: 'Emails' },
    { value: 'ticket', label: 'Tickets' },
  ],
  flags: [
    { value: 'p1_ticket', label: 'Open critical ticket' },
    { value: 'cancellation_intent', label: 'Cancellation language' },
  ],
  measures: [
    { value: 'count', label: 'How many', unit: 'signals', min: 0, max: 1000 },
    { value: 'flagged', label: 'How many carrying a risk flag', unit: 'signals', min: 0, max: 1000 },
    { value: 'avg_sentiment', label: 'Average sentiment', unit: 'from -1 to 1', min: -1, max: 1 },
    { value: 'days_since_last', label: 'Days since the last one', unit: 'days', min: 0, max: 90 },
  ],
  presets: [
    {
      key: 'signal:jira_ticket_volume',
      label: 'Jira: tickets opened',
      description: 'Tickets opened in Jira in the last 30 days. Fewer is healthier.',
      default_weight: '1.0',
      settings: JIRA_TICKETS,
      available: true,
      unavailable_reason: '',
    },
    {
      key: 'signal:zendesk_ticket_volume',
      label: 'Zendesk: tickets opened',
      description: 'Tickets opened in Zendesk in the last 30 days. Fewer is healthier.',
      default_weight: '1.0',
      settings: { ...JIRA_TICKETS, name: 'Zendesk: tickets opened', source: 'zendesk' },
      available: false,
      unavailable_reason: 'Connect Zendesk first',
    },
    {
      key: 'signal:slack_threads',
      label: 'Slack: threads raised',
      description: 'Slack threads about the customer in the last 30 days.',
      default_weight: '1.0',
      settings: { ...JIRA_TICKETS, name: 'Slack: threads raised', source: 'slack', kind: 'message' },
      available: false,
      unavailable_reason: 'Connect Slack first',
    },
  ],
};
