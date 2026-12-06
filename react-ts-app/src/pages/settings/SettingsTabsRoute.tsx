import { Outlet, useLocation } from 'react-router-dom';
import { useAppSelector } from '../../hooks';
import type { Capability } from '../../features/auth/authSlice';
import { SettingsTabsSlot, Tabs } from '../../components/ui';
import { settingsTabsFor } from './workspaceSettingsNav';

const NO_PERMISSIONS: Capability[] = [];

/** The route element of a merged settings page (settings production spec
 *  §4.2, §10.3): its tab row, one link per tab this person may open, handed
 *  to the page's SettingsFrame through SettingsTabsSlot. */
export function SettingsTabsRoute() {
  const permissions = useAppSelector((state) => state.auth.user?.permissions ?? NO_PERMISSIONS);
  const { pathname } = useLocation();
  const found = settingsTabsFor(pathname, permissions);
  // A lone tab is a control that does nothing: it cannot be switched away
  // from, and it restates the page heading directly under it. So a page that
  // *declares* one section shows no strip at all, and SettingsFrame's own h1
  // is the heading, which is also why the frame only reserves the two-line
  // intro when a row exists. Health scoring is the first page in this state;
  // it gains a second tab (Accounts) in delivery 2 and the strip appears
  // then, with no change here.
  //
  // `defines`, not `tabs.length`: a page whose four tabs are narrowed to one
  // by this reader's permissions keeps its strip. There the row still says
  // the page has sections and which one they are on, and dropping it would
  // change an existing screen for a CSM as a side effect of a new page.
  const row =
    found && found.defines > 1 ? (
      <Tabs label={`${found.item.label} sections`} value={found.current} items={found.tabs.map((tab) => ({ key: tab.path, label: tab.label, to: tab.path }))} />
    ) : null;
  return (
    <SettingsTabsSlot.Provider value={row}>
      <Outlet />
    </SettingsTabsSlot.Provider>
  );
}
