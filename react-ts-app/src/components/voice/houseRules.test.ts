import { houseRuleSuite, rowsIconsTargetsSuite, uiRuleSuite } from '../../test/houseRules';

// The house rules (revenact-design §4) and the foundations rules over the voice screen.
const files = import.meta.glob('./*.tsx', { query: '?raw', eager: true, import: 'default' }) as Record<string, string>;

houseRuleSuite('voice house rules', files);
rowsIconsTargetsSuite('voice rows, icons and targets', files);
uiRuleSuite('voice foundations rules', files);
