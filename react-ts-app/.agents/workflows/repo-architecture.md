---
description: Full repository architecture, module map, and data flow reference for the Alfred SaaS app
---

# Alfred SaaS — Repository Architecture & Flow

## Tech Stack

| Layer | Technology |
|---|---|
| Framework | React 19 + TypeScript (Vite) |
| Styling | Tailwind CSS v4 |
| State Management | Redux Toolkit (RTK) |
| Routing | React Router v7 |
| Form Validation | Zod |
| Icons | Lucide React |
| Flow Builder | @xyflow/react (React Flow) |
| Charts | Recharts |
| Build Tool | Vite v8 |

---

## Top-Level Directory Map

```
react-ts-app/
├── .agents/workflows/          ← Workflow knowledge files
├── .claude/skills/             ← Agent skills: testing, soc2-dev, playwright-cli (browser
│                                  automation via `npm run pw -- <cmd>`), and the design set
│                                  (start at revenact-design/SKILL.md; it routes to
│                                  impeccable, ui-ux-pro-max, emil-design-eng, ...)
├── src/
│   ├── App.tsx                 ← Route definitions (root)
│   ├── main.tsx                ← React entry point, Redux Provider
│   ├── store.ts                ← Redux store (auth + tasks reducers)
│   ├── hooks.ts                ← Typed useAppSelector / useAppDispatch
│   ├── index.css               ← Global base styles
│   ├── App.css                 ← App-level utility styles
│   ├── assets/                 ← Static assets
│   ├── lib/                    ← apiClient.ts — fetch wrapper to revenact-backend
│   ├── e2e/                    ← journey tests; bundleIntake.test.tsx (agent bundles delivery 2: department queue, newer-message refresh, saved edits, phone panel), bundleOutside.test.tsx (delivery 3: outside steps edited from live lists, run, retried and linked)
│   ├── features/               ← Redux slices & business logic
│   │   ├── auth/               ← Auth state, thunks, Zod schema
│   │   ├── attention/          ← attentionApi.ts — plain fetch wrappers (no slice) for the
│   │   │                          Overview's attention list: fetch, snooze, unsnooze
│   │   ├── tasks/              ← Tasks slice (create task from CallSense AI actions)
│   │   ├── pipelines/          ← the Pipelines book: types, API, kinds (OPPORTUNITIES_KIND, RISKS_KIND), URL state, chips
│   │   ├── segments/           ← Segments: types, API, the field registry mirror, the rule sentence and draft, list filters → rules, URL state
│   │   ├── surveys/            ← Surveys: types, API (the public pair sent without a session), the question per type and its bands, display text, refusals at fields, URL state; testSurveys.ts (stubSurveys)
│   │   ├── rules/              ← Rules: types, API, choices and the backend's sentences, the rule as a sentence, the draft and its checks, refusals at fields, URL state; testRules.ts (stubRules, runNight)
│   │   ├── plans/              ← Plans: types, API, options and sentences, dates and words, URL state and the remembered view, the New plan and template drafts, refusals at fields; testTemplates.ts, testPlans.ts (stubPlans)
│   │   ├── campaigns/          ← Campaigns: types, API (the unsubscribe pair sent without a session), options and sentences, the editor's draft, refusals at fields or the Send button, URL state; testCampaignFixtures.ts, testCampaigns.ts (stubCampaigns)
│   │   ├── canvas/             ← Canvas: types, API, a pure board model (every edit a function, no store slice), options and display text, refusals at fields; testCanvases.ts (stubCanvases), testCanvasFixtures.ts
│   │   ├── brain/              ← Brain: the scope contract (types), the scope choice (`?scope=`, `localStorage`, the 403 fallback — the only file here that touches storage), display text (SAY and formatters), API wrappers over `/brain/`; no store slice (read through hooks instead); testBrain.ts (stubBrain), testBrainFixtures.ts; `deskText.ts` (record paths and rule review counts shared with My work); `testDeskFixtures.ts` (the shared desk test people and review); What's being done's copy (`doingText.ts`), types and API; testDoingFixtures.ts; What customers are saying's copy (`customersText.ts`) and types; `scopeQuery.ts`; testCustomersFixtures.ts
│   │   ├── agents/             ← Agent actions and bundles: agentsApi, agentsText, types, bundleTypes.ts, bundlesApi.ts, bundleText.ts (the bundle copy), whenText.ts (the leaf module for "when" wording), testBundles.ts, testBundleFixtures.ts, fastLaneText.ts (the Fast lane section's words and rules)
│   │   ├── work/               ← Work: the feed, team queue, tasks, settings; queues.ts (the inbox queues and their counts), workTabs; QueueScope (queue, department or Unassigned, for the team feed); unmatched.ts (the Needs a customer list: types, list, match and dismiss calls, words, railCount), testUnmatched.ts (stubUnmatched)
│   │   ├── graph/              ← graphTypes.ts, filters.ts (no slice)
│   │   └── counter/            ← Legacy counter slice (unused)
│   ├── layouts/                ← Shell layouts
│   │   └── DashboardLayout.tsx
│   ├── components/             ← Reusable UI components
│   │   ├── auth/               ← ProtectedRoute guard
│   │   ├── layout/             ← Sidebar, Navbar
│   │   ├── shared/             ← Multi-domain components (Summary; ActivityFeed and PinnedAttributes are unused — see "Adding a New Activity Tab" below and §4.4 of docs/04-app-flow.md)
│   │   ├── accounts/portfolio/ ← AccountPanels, accountKind (ACCOUNT_KIND) for the Accounts list and board
│   │   ├── accounts/detail/    ← the account page: AccountHeader, AccountTiles, AccountPulseBreakdown, AccountDetailsTab, MapsTab (components/canvas/), useAccount
│   │   ├── pipelines/          ← OpportunityFormModal, RiskFormModal, KanbanBoard (the Deals & risks board); portfolio/ holds the Pipelines book's parts
│   │   ├── segments/           ← the rule editor and value inputs, preview, sharing, rows, tiles, header, Members and Changes tabs
│   │   ├── surveys/            ← score buttons, audience fields and count, preview, send row, header, tiles, Answers, Not answered
│   │   ├── rules/              ← switches (dialog and in-place confirm), rule row, When and Then fields, Test this rule, the rule's header and nights, ReviewDecision (the shared Approve / Skip)
│   │   ├── plans/              ← row parts and row, filters, list, board, the New plan steps, a plan's header, timeline and editors, template milestones, Save as template, a record's Plans section
│   │   ├── campaigns/          ← row parts and row, a campaign's header, old recipients, audience and message fields, the preview pane, the confirm step and dialog, sends and deliveries
│   │   ├── contacts/           ← ContactsToolbar, ContactList(Item), ContactProfile, HistoryItems, ContactFormModal
│   │   ├── dashboard/charts/   ← Shared Recharts chart components (AI Trending)
│   │   ├── canvas/             ← MapsTab/MapRow/NewMapDialog (shared by both record pages), MapBoard/PersonNode/RelationshipEdge/EdgeLabelMenu/NodeMenu (React Flow), PersonCard/PersonPanel/NotOnMapTray/AddRelationshipDialog/PeopleList, facts.tsx, useMap, useRecordMaps, useUnsavedGuard
│   │   ├── brain/              ← What changed and What's being done (Waiting on you was removed in work in one place delivery 2): ScopeSwitch, useBrainScope, useChanged, useKept, ScopeBriefCard, MovesList, WhyPanel, MeasureTable, ChangedSkeleton, LostAccessNotice, useDoing, InitiativeForm, InitiativeRow, DoingPlanRow, DoingRuleRow, DoingSkeleton, KnowledgeByFunctionPanel (shown on What's being done), useScopedRead, Figured, CustomerLists, ScoresPanel, SentimentPanel, CustomersSkeleton, styles; own house-rules suite
│   │   ├── agents/             ← agent action parts (ActionsGridForm, AgentCard, UndoAction, DraftPanel and others); MessageSources (Reading messages); FastLane (the fast lane form, and FastLaneSummary for members); ActivityRow, ActivitySkeleton and useActivity are gone with the Activity page
│   │   ├── work/               ← Work: Mine (useFeed, useFeedSource, useFeedCount, useFeedSettle, FeedGroups, FeedRow and its kinds, QuickAdd, WorkToast, FeedSkeleton, KeepQueryRedirect), My team (useTeamQueue, TeamQueue, AskTheAgent), the inbox parts (useQueues, QueueRail, KindChips, BundleRow, BundleSheet, BundlePanel, BundleStep, BundleStepFields, BundleOutsideFields, PickSelect, PickSearch (controlled by its caller), usePickList, StepLinks, PlaceholderText, BundleReject, BundleSource, NewerMessage, useBundle, TeamPeople, NeedsCustomer and MatchDialog (the messages that matched no customer, drawn by TeamQueue); the Team and Activity parts are gone), Copilot's Next up (NextUpCard, InlineAnswer), the task panel (TaskPanelHost, TaskSheet, TaskFields, RecordEditor, TaskFacts); own house-rules suite
│   │   └── organizations/      ← Org domain components; portfolio/ holds the list page's (see below)
│   └── pages/                  ← Route-level page components
│       ├── auth/               ← Login page
│       ├── organizations/      ← List, Board, Details (org detail view)
│       ├── accounts/           ← List and Board (the Accounts portfolio), Details (the account page)
│       ├── contacts/           ← ContactsPage (list + profile), ContactsFrame
│       ├── copilot/            ← AI Copilot module (Home, Chat, Cockpit)
│       ├── scenarios/          ← ScenariosHome (Rules and Canvas tabs); the visual scenario builder (React Flow)
│       ├── rules/              ← RulesTab, RuleBuilder (the modal routes), RulePage
│       ├── plans/              ← ProjectsHome (List / Board), NewPlan (the modal routes), PlanPage, TemplatesPage, TemplateEditor
│       ├── settings/           ← Workspace settings: routes.tsx (settingsRoutes), workspaceSettingsNav.ts (the grouped nav), General, Defaults and the other pages
│       ├── integrations/       ← Integrations catalogue page
│       ├── pipelines/          ← List and Board (one book of opportunities or risks)
│       ├── segments/           ← SegmentsList, Builder, SegmentPage
│       ├── surveys/            ← SurveysHome (Sends, and Logged scores = SurveysPage), SurveyBuilder, SendPage, HostedForm (/s/:token, public)
│       ├── campaigns/          ← CampaignsHome, CampaignBuilder, CampaignPage, Unsubscribe (/u/:token, public)
│       ├── canvas/             ← CanvasPage (the gallery: search, Show more), MapEditor (a live stakeholder map, @xyflow/react)
│       ├── brain/              ← BrainRoutes; WhatChangedPage, DoingPage, CustomersPage (/brain/customers), Graph, FeatureRequests, Anomalies, every member (the last three scoped; curation `view_all_accounts`); testPages.tsx (renderBrain)
│       ├── work/               ← WorkRoutes; WorkInbox (/work); MyWorkPage (Mine's body), HistoryPage, ActivityRedirect; /work/mine, today, recommended, team and activity redirect into /work; testPages.tsx (renderWork, renderPage)
│       └── dashboard/          ← Analytics dashboards (Health, Ticket, AI Trending)
├── index.html
├── package.json
├── vite.config.ts
├── tailwind.config.js
└── tsconfig*.json
```

---

## Route Map (`src/App.tsx`)

```
/                              → Redirects to /dashboard (if authed) or /login
/login                         → [PUBLIC] Login page (no layout)

/  (DashboardLayout + ProtectedRoute)
├── dashboard/                 → DashboardFrame (scroll + p-4); tree in pages/dashboard/routes.tsx
│   ├── (index)                → Redirects to /dashboard/overview
│   ├── overview               → Overview (attention list + Revenue/Health/Support headline cards)
│   ├── revenue/               → AreaLayout area="revenue" (index → forecast)
│   │   ├── forecast           → ForecastContainer → forecast/ControlsView
│   │   ├── customers          → CustomerOverviewContainer → customer-overview/ControlsView
│   │   └── products           → ProductUsageContainer → product-usage/ControlsView
│   ├── health/                → AreaLayout area="health" (index → triage)
│   │   ├── triage | divergence | movement | renewals | distribution
│   │   │                      → HealthOverviewContainer → the matching health-overview view
│   │   ├── usage              → UsageOverviewContainer → usage-overview/ControlsView
│   │   └── activity           → ActivityContainer → activity/ControlsView
│   ├── support/               → AreaLayout area="support" (index → tickets)
│   │   ├── tickets            → TicketOverviewContainer → ticket-overview/ControlsView
│   │   └── topics             → AITrendingTopics → ai-trending/ControlsView
│   ├── advance, advance/*     → Legacy redirects (redirects.tsx, LEGACY map in areas.ts), query kept
│   └── custom                 → Redirects to /dashboard/overview
├── health                     → Redirects to /dashboard/health/distribution
├── organizations/
│   ├── (index)                → Redirects to /organizations/list
│   ├── list                   → Portfolio (List.tsx on GET /organizations/portfolio/)
│   ├── board                  → Board (Board.tsx: PortfolioBoard on GET /organizations/portfolio/)
│   └── :id …                  → Organization page (Details.tsx: the story, on GET /organizations/{id}/story/)
│       └── plans/new          → RecordPlanRoute (the New plan modal over the page)
├── accounts/                  → (list, board and :id all under AccountsAskLayout, one AskProvider — spec 2026-09-29 §3)
│   ├── (index)                → Redirects to /accounts/list
│   ├── list                   → Portfolio (List.tsx on GET /accounts/portfolio/, ACCOUNT_KIND)
│   ├── board                  → Board (Board.tsx: PortfolioBoard on GET /accounts/portfolio/)
│   └── :id …                  → Account page (Details.tsx: the account's story, on GET /accounts/{id}/story/)
│       └── plans/new          → RecordPlanRoute (the New plan modal over the page)
├── copilot                    → Copilot AI module (Home / Chat / Cockpit)
├── scenarios/
│   ├── (layout: ScenariosHome — ?tab=rules|canvas; Canvas is ScenariosList)
│   │   ├── (index)
│   │   └── rules/new          → NewRuleRoute (the rule builder modal over the list)
│   ├── rules/:id              → RulePage (?run=<id> opens a night)
│   │   └── edit               → EditRuleRoute (the owner's; a notice for anyone else)
│   ├── create                 → the canvas builder (unchanged)
│   └── :id                    → the canvas builder (unchanged)
├── work/*                     → WorkRoutes (the inbox at /work; mine, today, recommended, team and activity redirect into it)
├── brain/*                    → BrainRoutes (every page open to all; `/brain/waiting` and `/brain/review` redirect to `/work?queue=mine&kind=approval`, `/brain/initiatives` to Doing)
├── projects/
│   ├── (layout: ProjectsHome — List or Board; filters in the URL)
│   │   ├── (index)
│   │   └── new                → NewPlanRoute (?template=<id>)
│   ├── templates              → TemplatesPage
│   │   ├── new                → NewTemplateRoute
│   │   └── :templateId/edit   → EditTemplateRoute (the owner's; a notice for anyone else)
│   └── :id                    → PlanPage
├── settings/                  → WorkspaceSettingsLayout (pages/settings/routes.tsx)
│   ├── (index)                → Redirects to /settings/general
│   ├── general                → GeneralSettingsPage (workspace, ownership transfer)
│   ├── people                 → UserManagement [manage_users]
│   ├── connections            → Integrations
│   ├── billing                → BillingSettingsPage
│   ├── data                   → SettingsPage (attributes, Filter, Download)
│   ├── defaults               → DefaultsPage (Currency + New organisations)
│   ├── products, entity-uploads → ProductsPage, EntityUploadsPage
│   ├── work/                  → SettingsTabsRoute (index → work/recommendations)
│   │   └── recommendations, tasks, notifications, briefs → WorkRecommendationsPage, WorkTasksPage, WorkNotificationsPage, BriefDeliveryPage
│   ├── agents/                → SettingsTabsRoute
│   │   ├── (index)            → AgentsSettingsPage
│   │   └── actions            → AgentActionsPage
│   ├── ai/                    → SettingsTabsRoute (index → ai/attributes)
│   │   ├── attributes         → AIAttributesPage
│   │   └── skills, usage, feedback → SkillsPage, AgentsPage, FeedbackLogPage [view_all_accounts]
│   ├── developers/            → SettingsTabsRoute (index → developers/webhooks)
│   │   └── webhooks, agent-access → WebhooksPage, AgentAccessPage
│   ├── recommendations, work-tasks, work-notifications, brief-delivery, agent-actions,
│   │   ai-attributes, ai-skills, ai-usage, ai-feedback, webhooks, agent-access,
│   │   ai-agent               → Redirects to their tab (KeepLocation: query and hash kept)
│   └── currency, global-presets, activities, connect-widget → Redirects (Defaults, General)
├── integrations               → Redirects to /settings/connections (query and hash kept)
├── profile                    → My Profile (any role)
├── users                      → Redirects to /settings/people
├── contacts                   → ContactsPage (list + profile panel)
├── contacts/:id               → ContactsPage, that person chosen
├── contacts/list              → Redirects to /contacts
├── pipelines/
│   ├── (index)                → Redirects to /pipelines/list
│   └── (layout: PipelinesAskLayout — one Ask conversation above both routes and both kinds)
│       ├── list                → PipelinesList (List.tsx on GET /pipelines/<kind>/, ?kind=risks)
│       └── board               → PipelinesBoard (Board.tsx: stage columns, moves PATCH the item)
├── segments/
│   ├── (layout: SegmentsList — GET /segments/, scope and search in the URL)
│   │   ├── (index)
│   │   └── new                → NewSegmentRoute (the builder modal over the list)
│   └── :id                    → SegmentPage (?tab=members|changes)
│       ├── edit               → EditSegmentRoute (the builder modal over the page; owner,
│       │                        a read-only notice for anyone else)
│       ├── survey             → SurveySegmentRoute (Survey these: the survey modal, the segment chosen)
│       └── rule               → RuleSegmentRoute (Automate: the rule builder, the segment chosen)
└── surveys/
    ├── (layout: SurveysHome — ?tab=sends|logged; Logged scores is SurveysPage)
    │   ├── (index)
    │   └── new                → NewSurveyRoute (the survey modal over the list)
    └── :id                    → SendPage (?answers=detractors|comments)
        └── edit               → EditSurveyRoute (a draft whole; after the send name and sharing;
                                 a notice for anyone but the owner)
├── campaigns/
│   ├── (layout: CampaignsHome — ?tab=mine|shared, ?archived=1)
│   │   ├── (index)
│   │   └── new                → NewCampaignRoute (the editor over the list)
│   ├── create                 → Redirects to /campaigns/new
│   └── :id                    → CampaignPage (?send=<id> opens a send)
│       └── edit               → EditCampaignRoute (the owner's; a notice for anyone else)

Outside the guard and the shell: /s/:token → HostedForm and /u/:token → Unsubscribe (public, no session, light only).
```

---

## App Shell & Layout

```
main.tsx
  └── <Provider store={store}>
        └── <App />
              └── <BrowserRouter>
                    ├── /login → <Login />
                    └── / → <ProtectedRoute>
                              └── <DashboardLayout>
                                    ├── <Sidebar />      ← collapsible, hover-expand
                                    ├── <Navbar />       ← hidden on the canvas builder
                                    └── <Outlet />       ← page content rendered here
```

**Sidebar sections (left nav):**
- **Top**: Dashboard, Communications
- **ENTITIES**: Organizations, Accounts, Contacts, Pipelines
- **CUSTOM OBJECTS**: SFDC Opportunity, Product Feedbacks
- **TOOLS**: Segments, Project Management, Scenarios, Surveys, Campaigns, Canvas
- **SETUP**: Settings, Lifecycle, Health, Users (admin-only), Integrations

No footer — account actions (profile, sign out) live in the Navbar's
avatar menu instead (see below), not the sidebar.

> Note: The `DashboardLayout` hides the `<Navbar />` and removes padding on the canvas builder (`/scenarios/create`, `/scenarios/:id`) to give it a full-canvas feel; `/scenarios` and the rule pages are framed pages under the Navbar.

---

## State Management (`src/store.ts`)

```
Redux Store
├── auth (authSlice)
│   ├── isAuthenticated: boolean
│   ├── user: { id, email, name, avatar, role, organisation, is_active } | null
│   ├── accessToken: string | null
│   ├── refreshToken: string | null
│   ├── isLoading / error         ← login only
│
├── userManagement (userManagementSlice)
│   ├── csms: CSM[]              ← admin's own org, User Management page
│   ├── isLoading: boolean
│   └── error: string | null
│
├── tasks (tasksSlice)
│   └── tasks: Task[]          ← Created from CallSense AI action items
│
└── counter (counterSlice)     ← Legacy, unused
```

**Persistence keys in localStorage:**
- `revenact_access_token`
- `revenact_refresh_token`
- `revenact_user`

---

## Feature Modules

### 1. Auth, Profile & User Management (`features/auth/`, `features/userManagement/`)

Wired to the real backend — see `revenact-backend/.agents/workflows/auth-flow.md`
for the full server-side flow (org signup, login, logout, own-profile
editing, admin User Management).

| File | Role |
|---|---|
| `features/auth/authSlice.ts` | Redux slice — `login`/`logout`/`refreshSession`/`fetchMe`/`updateProfile`/`changePassword` thunks, localStorage hydration. Exports the shared `User`/`Organisation` types. |
| `features/auth/loginSchema.ts` | Zod schema: email (required) + password (min 8 chars, matches backend) |
| `features/userManagement/userManagementSlice.ts` | Redux slice — `fetchCSMs`/`addCSM`/`updateCSM`, admin-only. `CSM` is just the `User` type. |
| `lib/apiClient.ts` | Fetch wrapper — auto-attaches the access token, auto-refreshes on a `401` (retries once, then forces logout if that also fails) |
| `components/auth/ProtectedRoute.tsx` | Redirects to `/login` if not authenticated |
| `components/auth/AdminRoute.tsx` | Redirects to `/dashboard` if `user.role !== 'admin'` — nested inside `ProtectedRoute`, so auth is already guaranteed |
| `pages/profile/Profile.tsx` | `/profile` — any role. View + edit own name, change password (needs current password) |
| `pages/users/UserManagement.tsx` | Settings › People & teams, `/settings/people` (gated on `manage_users`; `/users` redirects there) — list/add/edit/deactivate the org's members |
| `pages/users/DepartmentHeadsSection.tsx` | Department heads under Members (Slack escalations D2): one select per function, saved on change with Undo, read only without `manage_org_settings` |
| `features/knowledge/functionHeads.ts` | `/function-heads/` read and PATCH, the `HEADS` and `TEAM` copy and `teamLine` (the account team's line for an off-duty or empty row); `testHeads.ts` is the tests' stub and fixtures (`stubAccountTeam`, `TEAM_MEMBERS`) |
| `components/organizations/detail/AccountTeamCard.tsx` | The Account team card, last on an organisation's Details: one row per function, Customer Success the owner, pickers for view-all-accounts |
| `features/agents/escalationText.ts` | Slack escalations D4: the escalation's sentences (`handlerLines`, "Runs last", the Change form's copy, the reply's marker and chip words) and the reply's placeholder/marker conversion |
| `components/work/EscalationHandler.tsx` | The "Handled by" block of an escalation bundle: source line, person, and the Change form (Person and Department selects, Save, Cancel); a row in the panel, not a card |
| `features/agents/diagnoseText.ts` | Guided diagnose demo D1: a ticket-led diagnosis's words (`DIAGNOSE`), the related groups in order (`relatedGroups`), dates ("16 Oct", "2 days ago") and the "What I found" lines (`factLines`) |
| `components/work/DiagnoseRelated.tsx` | Guided diagnose demo D1: the related Jira issues, conversations, emails and notes inside the diagnosis bubble, with links and the Named / No reply yet badges |
| `components/work/DiagnoseFacts.tsx` | Guided diagnose demo D1: "What I found", the server's checked facts, one line each |
| `features/agents/plannedText.ts` | Guided diagnose demo D3: the planned steps' card words (`PLANNED`), which steps get a card (`isPlannedCard`), "Created KAN-12, ..." (`createdText`), a reply's address list (`addressesOf`, `addressList`) |
| `components/work/PlannedSteps.tsx` | Guided diagnose demo D3: the planned steps' cards under the question (`PlannedAsk`: Jira with Change, the reply, the Slack summary) and what each did (`PlannedResult`) |
| `components/work/GuidedEmail.tsx` | The guided conversation's email card and its editor (To, Subject, Message), shared by the draft and the planned reply |
| `components/work/ReplyText.tsx` | The escalation reply's field: placeholders shown as `[Jira key]` / `[Jira link]` markers with removable chips, never typed |
| `features/organizations/linkText.ts` | The words of the link lines: a ticket line, "From Slack: ... in #channel", "Linked to N items you can't see" |
| `components/organizations/detail/LinkLines.tsx` | `TicketLines` under a Slack item and in its sheet, `FromSlackLine` under a ticket (opens the thread sheet) |
| `components/layout/Navbar.tsx` | Top-right avatar opens an account menu — "My Profile" (→ `/profile`) and "Sign out" (→ `logout` thunk). Closes on an outside click. |

No signup UI yet — that backend endpoint exists and is documented, but
organisations are still created via `curl`/the API directly. People & teams
is no longer in the app sidebar; the Settings nav shows it only to someone
with `manage_users` (`pages/settings/workspaceSettingsNav.ts`).
Account actions used to live in a sidebar footer; that's gone now — the
Navbar's avatar menu is the only place to reach Profile/Sign out.

Real test users (see `revenact-backend`'s README): `alice@acme.io` /
`supersecret1` (admin, Acme Inc), `carl@acme.io` / `csmpassword1` (CSM,
same org).

---

### 2. Dashboard (`pages/dashboard/`)

Three areas — Revenue, Health, Support — under one route tree (`areas.ts`
lists them, `routes.tsx` renders them; see the Route Map above for the full
tree and Component Dependency Graph below for how the pieces wire together).
Health alone carries seven sub-views (Triage, Divergence, Movement, Renewals,
Usage, Activity, Distribution) off three containers.

#### Overview (`pages/dashboard/overview/`, `features/attention/`)

The landing page at `/dashboard/overview`, not an area itself: a ranked
attention list beside a headline card per area.

| File | What it holds |
|---|---|
| `features/attention/attentionApi.ts` | Plain `apiFetch` wrappers, no slice: `fetchAttention(query)` (`GET /dashboard/attention/`), `snooze(key, {days} \| {done: true})`, `unsnooze(key)` (`DELETE`, key URL-encoded) |
| `overview/AttentionList.tsx` | The "Needs attention" panel — renewal, risk, going-quiet, support and anomaly rows in the server's order. Snooze/Done are optimistic, held in local state keyed by item so the Undo line keeps its place until the filter changes or the page is left (`Overview.tsx` keys the whole list by the query string, and only refetches on a filter change). Stale rows (refetch in flight, failed load) are read-only; focus moves to Undo and back |
| `overview/HeadlineCards.tsx` | Revenue, Health and Support cards, each reading the same slice/endpoint its area page does (`forecastSlice`, `healthSlice`, `ticketsSlice`) so the Overview can never disagree with the area it links to |
| `overview/fixtures.ts` | `mockOverviewFetch` — a URL-routed fetch stub across the four endpoints the page touches, used by all three overview test suites |

`Overview.tsx` itself owns the attention fetch (`useDashboardFilters` →
`fetchAttention`), keeps the last good list on screen dimmed during a
refetch, and renders `DashboardToolbar` with no sub-views alongside the
`AttentionList` / `HeadlineCards` grid.

#### Drill-down (`pages/dashboard/drill/`)

One drill panel for the whole dashboard, not one per view — opening a second
number replaces what the first was showing.

| File | What it holds |
|---|---|
| `types.ts` | `DrillRow`, `DrillSource` (`{kind: 'rows', rows}` for a list already computed client-side, or `{kind: 'server', path, query, segment}` for one fetched on open), `DrillRequest` (`title`, `figure`, `source`) |
| `context.ts`, `DrillContext.tsx`, `useDrill.ts` | `DrillProvider` — mounted once by `DashboardFrame`, outside `AreaLayout` — holds the one open `DrillRequest` plus the trigger element to return focus to on close; `useDrill()` exposes `open(request, trigger)` / `close()` |
| `DrillPanel.tsx` | The panel itself: `role="dialog"`, `aria-labelledby` the title. A 360px panel over the Ask rail (`lg:absolute`, right edge of the frame) from `lg` (1024px), so it never narrows the figures; a full-screen `aria-modal="true"` sheet with its own Tab/Shift+Tab focus trap below it. Escape and the close button both call `close()`; focus is moved to the close button on open and returns to the trigger on close. Renders a `RowList` for a `rows` source, or fetches and renders a `server` one — showing "Showing n of count" when the backend's own response is truncated |
| `drillApi.ts` | `fetchDrill` — `GET <path>?<query>&drill=<segment>` — and `formatDetail`, which words one line per row for the segment's `value_label` (tickets, interactions, ARR, downside, expected expansion, days since contact) |
| `DrillTargets.tsx` | A `sr-only` (visible on focus) list of real `<button>`s standing in for a Recharts segment's own click handler, since the SVG it draws isn't keyboard-reachable |
| `rows.ts` | `fromHealthRows` / `fromUsageRows` — the one place a `HealthDataRow`/`UsageAccount` becomes a `DrillRow`, so every Health and Usage view maps the same fields the same way |
| `testDrill.ts` | Shared test doubles (`mockFetchRouted`, `drillResponse`) for a view's own server-drill tests |

`Kpi` (`shared/Kpi.tsx`) takes an optional `onDrill`; given one, it renders as
a `<button aria-label="<label> <figure>, show accounts">` instead of a plain
`<div>`. A drill only ever opens where the list behind the figure is
complete: every Health view turns every drill off on a `truncated` book,
Usage's three seat tiles and its band chart stay off until
`stats.scatter.length >= kpis.measured_count`, and Product Usage
(`product-usage/ControlsView.tsx`) has no drill at all — every figure there
is an aggregate across a product's own customers, never a set of accounts.
Organisations' own list (`pages/organizations/List.tsx`) reads a drill's
"Open as a list" as `?ids=3,7`, passes it to the portfolio endpoint, and shows
it as the removable chip "Opened from the dashboard (N)".

#### Ask Alfred (`pages/dashboard/ask/`, `pages/organizations/ask/`, `pages/contacts/ask/`, `pages/accounts/ask/`, `pages/pipelines/ask/`, `components/copilot/`)

| File | What it does |
|---|---|
| `components/copilot/CopilotRail.tsx` | The shared rail (`CopilotRail`) and `HistoryPopover`. `context: RailContext` (`railContext.ts`) is `{kind:'label'}` (Communications: `[About: …]` text prefix) or `{kind:'surface'}` (the Dashboard's, Organizations' or Contacts' structured `context` field). Props for `variant`, `top`, `thread`, `chipLabel` (per-question chips; absent in Communications), `draft`, `onSent`. `HistoryPopover` tags a conversation with `originTag`. Assistant replies always render as plain text, never the Markdown `AnswerText` formatting `/copilot` uses — including a reply withheld from a reader with narrower visibility in a shared session |
| `components/copilot/useCopilotThread.ts` | Sending on one conversation: pending, failed (`budget` on 429; a 400 refusal (`refusalMessage`) shows its own copy with no Retry; any other failure shows Retry), `retry` (resends the question's own context and focus, not the current screen). `refusalMessage(err, context)` takes the question's own context, since a `400`'s body keys (`account`, `focus`, `filters`, `contact`, `organization`) read differently per surface — Accounts' own `account`/`focus`/`filters` wording, checked first when `context.surface === 'accounts'`; Pipelines' `focus` names the item's kind ("You can no longer ask about this opportunity." / "…this risk.") |
| `components/copilot/dashboardLabels.ts`, `surfaceLabels.ts` | Chip text: `viewLabel`/`contextLabel` (dashboard), `surfaceLabel` (a question's chip on any surface), `originTag` (History's tag: the dashboard's area › view, "Organizations" followed by the server's own `origin.labels` (there is no `origin_label` field), or an organisation page's, a Contacts', an Accounts' or a Pipelines one's own server-built `label` — the Pipelines tag uses the `Target` icon) |
| `ask/useDashboardContext.ts` | Route + `SHARED_KEYS` → `DashboardContext` and its chip, read at send time |
| `ask/filterNames.ts`, `FilterNamesProvider.tsx` | `DashboardToolbar` reports the shared filters' option names for chips |
| `ask/context.ts`, `useAsk.ts`, `AskProvider.tsx`, `DashboardAskProvider.tsx` | One surface's conversation and thread (`AskProvider({surface, preferenceKey})`; the Dashboard's surface via `DashboardAskProvider`, Organizations' via `OrganizationsAskLayout`, Contacts' via `ContactsAskLayout`, Accounts' via `AccountsAskLayout`, Pipelines' via `PipelinesAskLayout`), `focusOn` (an opened Organizations account), a conversation from the other surface handed over by `askConversationId` in the navigation state, open state (`askPreference.ts`, written only by the Sparkles switch — an entry point opens the rail for that visit without touching it), focus, prefilled draft (`draft()`; a later `ask()` replaces it and its focus), history restore (`originPath.ts`); `useAsk()` is null outside the frame, so entry points hide in isolated view tests |
| `ask/AskRail.tsx` | The 320px glass rail (no header; hidden = not rendered) and the phone sheet (focus trap, Close, Escape/Close return focus to the Sparkles switch) |
| `ask/AskControls.tsx` | Communications' pill (New chat, History + popover, Sparkles switch), portaled into the Navbar's actions slot (`layouts/navActionsSlot.ts`, owned by `DashboardLayout`) |
| `ask/testAsk.tsx`, `components/copilot/testCopilot.ts` | `renderDashboard(url, view, width)`, `stubCopilot`, `postedBodies` |
| `components/copilot/AskAboutButton.tsx` | The shared "Ask about this" (Sparkles icon, quiet): types its `question` into the composer, focused on `focus`, and opens the rail without sending; the click stops there, so an item or card it sits inside never opens. Null outside an Ask provider. Used by `StoryItemRow` (the account/organisation story), `PipelineItem` (the List) and `PipelineCard` (the Board) |
| `pages/organizations/ask/` | `OrganizationsAskLayout` (the layout route above List and Board: `AskProvider` with the `organizations` surface and `revenact_organizations_ask`), `useOrganizationsContext` (view + `toContextFilters`), `portfolioOptions` (pages report the portfolio's filter options for chips), `useAskFocusOnOpen`, `testOrganizationsAsk` (`stubOrganizationsAsk`) |
| `features/organizations/askContext.ts` | `toContextFilters`/`fromContextFilters` (params ↔ the context's string form), `organizationsPath` (History restore), `organizationsLabel` (the chip) |
| `pages/contacts/ask/` | Contacts, the third Ask surface (spec 2026-09-28 §4.4): `ContactsAskLayout` (the layout route above `/contacts/:id?`, wrapping `App.tsx`'s route: one `AskProvider` with the `contacts` surface and `revenact_contacts_ask`, `ContactsFrame`'s `rail` slot holding `AskRail`), `useContactsContext` (path/query → `ContactsListContext` \| `ContactsPersonContext`, null on a bad id), `contactsNames.ts` (`ContactsNamesContext`/`useReportContactsNames`: `ContactsPage` reports the open person's name and place and the filtered organisation/account so a live question's chip can name them before the server has), `testContactsAsk` (`stubContactsAsk`, one fetch spy answering both the Contacts endpoints and the Copilot's) |
| `features/contacts/askContext.ts` | `contactsContextOf` (path/query → the context, one person or the set filters), `contactsLabel` (the chip: a stored `label` wins, a live one is built from `listParts`/the reported names, "Sentiment" appended from `focus`), `contactsPath` (History restore: `/contacts/:id` or `/contacts?<filters>`), `whyQuestion` (the "Why this sentiment?" draft, first name only) |
| `pages/accounts/ask/` | Accounts, the fourth Ask surface (spec 2026-09-29 §3): `AccountsAskLayout` (the layout route above `list`, `board` and `:id`, wrapping `App.tsx`'s route: one `AskProvider` with the `accounts` surface and `revenact_accounts_ask`, `OrganizationsFrame`'s `rail` slot holding `AskRail`, `bleed` on the account's page), `useAccountsContext` (path/query → `AccountsListContext` \| `AccountDetailContext`, dropping the query on the detail view so a tab or story filter never rebuilds it), `accountsNames.ts` (`AccountsNamesContext`/`useReportAccountsOptions`/`useReportAccountName`: the List and the Board report their portfolio's filter options, the account page (`Details.tsx`) its row's name, so a live question's chip can name them before the server has; each falls back to its placeholder — "Accounts", "This account" — until its page's own read lands), each account story item's `StoryItemRow` "Ask about this" (shared with the organization page) narrowing one question to it, spent by the send, `testAccountsAsk` (`stubAccountsAsk`, one fetch spy behind `stubAccountsPortfolio` + `stubAccountPage` + `stubCopilot`) |
| `features/accounts/askContext.ts` | `accountsContextOf` (path/query → the context, the view's filters or one account's id), `accountsLabel` (the chip: a stored `label` wins, a live one is built from `filterChips`/the reported names), `accountsPath` (History restore: `/accounts/list?<filters>`, `/accounts/board?<filters>` or `/accounts/:id`, reusing Organizations' `viewPath` rather than `/accounts`, whose redirect drops the query), `toAccountsFilters`/`fromAccountsFilters` (params ↔ the context's string form, reusing Organizations' `fromContextFilters`) |
| `pages/pipelines/ask/` | Pipelines, the fifth Ask surface (spec 2026-09-30 §3): `PipelinesAskLayout` (the layout route above `pipelines/list` and `pipelines/board`: one `AskProvider` with the `pipelines` surface and `revenact_pipelines_ask`, `OrganizationsFrame`'s `rail` slot holding `AskRail`, `scrollKey` per view and kind so a view or kind switch returns the shared scroll column to the top), `pipelinesNames.ts` (`PipelinesNamesContext`/`useReportPipelineOptions`: the List and the Board report their read's filter options with the kind they were read for, so a live chip can name them only when the reported read matches the asked kind), `testPipelinesAsk` (`stubPipelinesAsk`, one fetch spy behind `stubPipelines` + `stubCopilot`, with a server-shaped `label` by default via `pipelinesServerLabel`) |
| `features/pipelines/askContext.ts` | `pipelinesContextOf` (path/query → the context: kind, view, filters, through `pipelineUrlSearch`/`parsePipelineParams`), `pipelinesLabel` (the chip: a stored `label` wins, a live one is "Pipelines", the kind and `pipelineChips`, with the focus appended as "This opportunity"/"This risk", never part of a stored `label`), `pipelinesPath` (History restore: `/pipelines/list?<filters>` or `/pipelines/board?<filters>`, never `/pipelines`), `pipelineFocusFor`/`pipelineFocusOf`/`pipelineFocusLabel`/`pipelineAskQuestion` (the focus helpers, reusing the story Ask's `itemFocusLabel`/`itemAskQuestion` word templates) |

#### Ticket Overview (`tabs/ticket-overview/`)
Charts: `StatusDonut`, `PriorityDonut`, `AssigneesStackedBar`, `OriginBar`, `SentimentLineChart`, `KPIGrid`. The four countable KPIs (Total, On Hold, Positive/Negative sentiment) and every donut/bar's segments drill into `/tickets/stats/`; average lifetime and resolution rate stay plain — a rate isn't a set of tickets.

#### AI Trending Topics (`tabs/ai-trending/`)

**Charts rendered (3 rows):**
| Row | Components |
|---|---|
| Row 1 | `ActivityTypeDonut` (1/3) + `ActivityDetailedTable` (2/3) |
| Row 2 | `ActivitySentimentDonut` (1/3) + `SentimentOverTimeLine` (2/3) |
| Row 3 | `ActivitiesByAIAreaDonut` + `ActivitiesByAICategoryBar` + `ActivitiesByAISubCategoryBar` |

> All 6 donut charts use standardized `innerRadius={45}` / `outerRadius={60}` to prevent label clipping. Every donut/bar here carries a `DrillTargets` row into `/interactions/stats/`.

---

### 3. Organizations (`pages/organizations/` + `components/organizations/`)

The richest domain in the app. Three views:

#### List View (`pages/organizations/List.tsx`)
The portfolio (spec `docs/superpowers/specs/2026-09-25-organizations-portfolio-design.md`),
inside `OrganizationsFrame` (the dashboard's body, with the Ask rail in its `rail` slot), under `OrganizationsAskLayout`.

| Where | What |
|---|---|
| `features/organizations/portfolioTypes.ts`, `portfolioApi.ts` | The endpoint's contract; `fetchPortfolio`, `exportPortfolio` (CSV via the session), `bulkUpdate` |
| `features/organizations/portfolioParams.ts` | URL state ↔ API query (`parseParams`, `toUrlSearch`, `toApiQuery`, `filterQuery`) |
| `features/organizations/portfolioFields.ts` | The 34-field registry: label, place (header or one of six panels), formatter, sort key |
| `features/organizations/pinnedFields.ts`, `filterChips.ts` | Pins per user (localStorage, try/catch); chip labels and N-of-M text |
| `components/organizations/portfolio/usePagedRead.ts` | `usePagedRead` — the cursor-paged read itself, given any reader function and noun; reusable outside the portfolio kind |
| `components/organizations/portfolio/usePagedBook.ts` | `usePagedBook` — a page's frame read (rows only when flat) plus the M probe for "N of M", given any reader; `usePortfolio` and Pipelines' `usePipelineBook` both use it |
| `components/organizations/portfolio/usePortfolio.ts` | `usePagedPortfolio` (`usePagedRead` wired to the kind's `fetch`/`noun`: one cursor-paged read for the frame, each section, each board column) and `usePortfolio` (`usePagedBook` with the kind's query and `totalQuery`) |
| `components/organizations/portfolio/PortfolioSections.tsx` | `PagedSections` (grouped sections or one flat list with loading, empty and error states, for any book; Pipelines' `PipelineSections` uses it), `PortfolioSections` (it, in the portfolio kind's words), `EmptyBook`, `ItemSkeleton`/`RowSkeleton`, `EmptyState`, `ErrorBlock`, `MoreButton` |
| `components/organizations/portfolio/{usePagedRead,tileParts,filterParts,MoveToMenu,useSearchText,SelectionActionsBar}` | The shape-agnostic parts the Organizations, Accounts and Pipelines books share: the cursor-paged read, tiles, the Filters sheet and fields, the Move to… menu, the debounced search box, the selection bar with any choices and a date |
| `components/organizations/portfolio/{toolbarParts,filterParts,usePortfolioBulk,DismissibleAlert}` | More shared parts: `toolbarParts` (`ToolbarSearch`, `FiltersTrigger`, `SelectToggle`, `ToolbarActions`), `filterParts`'s `FilterSheetFooter`, `usePortfolioBulk` (selection, bulk apply and export, by any portfolio kind), `DismissibleAlert` |
| `components/organizations/portfolio/{useBoardMove,boardFrame,BoardColumn,PortfolioBoard}` | The board move machinery every board (Organizations, Accounts, Pipelines) shares: `useStageMove` (in `useBoardMove.ts`; `useBoardMove` is now a thin adapter over it for lifecycle), `boardFrame.ts` (frame inputs, drag state, settle timing), `StageColumn`/`CardSkeleton` (with an `avatar` prop; `BoardColumn` is a thin adapter over `StageColumn`), `BoardLayout`/`BoardSkeleton` (in `PortfolioBoard.tsx`) |
| `features/pipelines/*`, `components/pipelines/portfolio/*` | The Pipelines book: `pipelineTypes`, `pipelineApi`, `pipelineKinds` (`OPPORTUNITIES_KIND`, `RISKS_KIND`, date line, row → form record), `pipelineParams`, `pipelineChips`, `askContext` (Ask Alfred on Pipelines — see "Ask Alfred" above); `itemParts` (signal, date line, stage and priority tags, Part of), `ParentPicker` (the + Add form's server-searched organisation/account picker, over `/customers/?search=` and `/accounts/?search=`, replacing a static company list — `usePipelineForms` no longer takes `companies`; the forms take an optional `parentField`), `PipelineItem` (its facts line ends with the shared `AskAboutButton`, hidden while selecting), `PipelineSections`, `PipelineTiles`, `PipelineToolbar`, `PipelineFilters`, `PipelineBoard` and `PipelineColumn` (both take a `narrow` prop: `w-64` rather than `w-72` while the Ask rail is open from `sm`, collapsed Closed Lost staying `w-44`), `PipelineCard` (its facts row ends with the same `AskAboutButton`), `PipelineKindSwitch`, `PipelineModals`, `usePipelineBook`, `usePipelineMove`, `usePipelineForms`, `usePipelineParams`; `features/pipelines/testPipelines.ts` (`stubPipelines`) and `pages/pipelines/testPages.tsx` (`renderPipelines`) for tests |
| `features/segments/*`, `components/segments/*`, `pages/segments/*` | Segments: `segmentTypes`, `segmentApi`, `segmentFields` (the backend registry, mirrored and pinned by its test), `ruleSentence`, `ruleDraft`, `segmentErrors`, `fromListFilters`, `segmentParams`, `summaryFigures`; `RuleEditor`, `ValueInput`, `RecordPicker`, `Chip`, `PreviewPanel` + `usePreview`, `SharingFields`, `SegmentRow`, `SizeSparkline`, `SegmentTiles`, `SegmentHeader`, `MembersTab` (the one place the kind picks `AccountRow` under `ORGANIZATION_KIND`/`ACCOUNT_KIND` or `ContactListItem`), `MemberMenu` (on `MoveToMenu`), `KeptOut`, `ChangesTab`, `useSegment`; `features/segments/testSegments.ts` (`stubSegments`) and `pages/segments/testPages.tsx` (`renderSegments`, `renderInApp`) for tests |
| `components/organizations/portfolio/*` | `AccountRow`, `rowParts`, `AccountDetails`, `AccountSheet`, `SummaryTiles`, `PortfolioToolbar`, `FiltersPanel`, `PinFieldsMenu`, `FilterChips`, `SelectionBar`, `PortfolioSections`, `useSelection`, `usePins`, `usePortfolioParams`; for the board `PortfolioBoard`, `BoardColumn`, `BoardCard`, `AccountSidePanel`, `useBoardMove`, `boardMove`, `useEndSentinel` |
| `features/organizations/testPortfolio.ts`, `pages/organizations/testList.tsx` | Fixtures, `buildPortfolio`, `stubPortfolio`; `renderOrganizations(url, {width, nav, ask})`, `renderList`, `renderBoard`; `src/test/intersection.ts` (fake IntersectionObserver) |
| `components/organizations/portfolio/portfolioKind.ts`, `organizationKind.ts` | The portfolio kind the shared components read from `PortfolioKindContext` (endpoint, params, words, links, row line, panels, how a move saves); `ORGANIZATION_KIND` is the default |
| `features/accounts/*`, `components/accounts/portfolio/*` | The Accounts kind: `portfolioTypes`, `portfolioApi`, `ACCOUNT_PARAMS`, the 24-field `accountFields`, `accountPageParams`, `csat`, `AccountPanels`, `ACCOUNT_KIND`; `features/accounts/testPortfolio.ts`, `features/accounts/testAccountPage.ts` (`stubAccountPage`) and `pages/accounts/testDetail.tsx` (`renderAccountPage`), and `pages/accounts/testList.tsx` (`renderAccounts`) for tests |

#### Board View (`pages/organizations/Board.tsx`)
The portfolio as columns (spec §1 "Board", owner decisions 2026-09-26), in
`OrganizationsFrame` with the list's tiles, toolbar and chips on the same URL
state (`usePortfolioParams(BOARD_GROUP)`: an absent `group` is lifecycle here).
`PortfolioBoard` builds the columns from the frame's `groups` (`boardColumns`:
every lifecycle stage, Churn drop-only while churned accounts are hidden, with
a "Show churned" button). Each `BoardColumn` is one `usePagedPortfolio` read
with `group_value`, paged by `useEndSentinel` or Show more, and (Churn
excepted) carries a header "+" that opens `OrganizationFormModal` preset to
its stage; the toolbar's own Add has no preset. A card's **Move to…** is a
compact icon button in the card header ("Move <name> to…") that opens a menu
of the other stages — nothing moves until one is chosen, an outside press
(the shared `useDismiss` hook) closes it without moving focus, and it opens
on the side with more visible room, capped to fit. While a new frame loads,
the columns keep the old frame's inputs, so no column reads a new group with
an old key. A saved move stays on screen until the frame and both columns
have reloaded, and only then can the next move start. `useBoardMove` moves a card
optimistically, one move at a time, through `updateCustomer` (the single
PATCH); on success it announces "Moved X to Y." and only then reloads the
frame and the two columns touched; on failure it rolls back and surfaces a
dismissable alert with the server's reason. It hands Churn to
`ChurnOrganizationModal` instead of PATCHing (cancelling changes nothing).
`useOverlayActive` keeps the optimistic guess on screen until each read's
fresh page lands. From `sm` an opened card is `AccountSidePanel`, a non-modal
aside beside the board; below it, the modal `AccountSheet`, with column tabs
over snapping panels. `KanbanBoard` is no longer used here (the Deals & risks tabs keep
it). The Accounts board is this board with `ACCOUNT_KIND` (`pages/accounts/Board.tsx`).

#### Details View (`pages/organizations/Details.tsx`)
The organization's story (spec `docs/superpowers/specs/2026-09-26-organization-detail-design.md`,
delivery 1). It draws itself in `OrganizationsFrame` (no rail until delivery 3).

- **Reads:** `useOrganization` (the portfolio row by `ids` plus `GET /customers/{id}/`),
  `fetchAccountsForCustomer` (the chips) and `useStory` (`GET /organizations/{id}/story/`,
  cursor-paged). Four requests on landing; the other tabs read when first opened.
- **URL state:** `useDetailParams` (`features/organizations/detailParams.ts`):
  `tab`, `account`, `group`, `source`, `q`.
- **Header:** `OrganizationHeader` (initials, name, owner · lifecycle · last touch,
  signal, Edit, ⋯ Archive/Churn) and `HeaderTiles` (Health with `HealthBreakdown`,
  ARR, Renewal, Pulse; each of the last three jumps to its Details panel).
- **Story:** `StoryTab` → `AttentionBlock`, `StoryToolbar` (filters, `SourcesPicker`,
  search, + Add via `Menu`), `StoryStream` → `StoryItemRow`; `EmailThread` and
  `AddFlow` open in a `Sheet`. `AddFlow` reuses `TaskForm`, `NoteForm`, `CallForm`
  and `LogSurveyForm` from `components/organizations/activity/`.
  A Slack thread opens in `SlackThread` (`components/organizations/detail/`, a `Sheet`
  like `EmailThread`) from `StoryItemRow`; `features/organizations/slackApi.ts` holds its
  type, the read and the "Filed under" sentence, and `testSlack.ts` is the tests' stub.
- **Other tabs:** `DetailsTab` (`AccountsSection`, portfolio `AccountDetails`, `CustomerFacts` + `AIAttributesPanel`),
  `PeopleTab` (`ContactsTab`), `DealsTab` (items with the date line and Overdue; `KanbanBoard` from `sm`), `KnowledgeTab`
  (`CompanyViewTab` + `HeadlinesTab`), `FilesCallsTab` (`FilesTab` + `CallSenseTab`).
- **Tests:** unit tests beside each part in `components/organizations/detail/`, the
  house-rules scan and field coverage there, `Details.test.tsx` (integration with
  `testDetail.tsx`'s `renderOrganizationPage` and `testStory.ts`'s
  `stubOrganizationPage`), and `src/e2e/organizationDetail.test.tsx`.

---

### 4. Accounts (`pages/accounts/Details.tsx`)

The account's story (spec 2026-09-29 §2), read by the URL id alone.
- `useAccount` reads the portfolio row (`GET /accounts/portfolio/?ids=`) and the record (`GET /accounts/<id>/`); `useAccountPageParams` keeps `?tab=` and the story's filters.
- The organization page's detail parts render with `scope={{kind: 'account', id, name}}` (`features/organizations/detailScope.ts`): the Story on `/accounts/<id>/story/`, People, Deals & risks and Files on `/accounts/<id>/…`; the account thunks take no organisation id (`lib/accountPaths.ts`).
- Its own parts are in `components/accounts/detail/`; Custom objects is the restyled `shared/CustomObjectsTab`; Maps is the shared `components/canvas/MapsTab`.

---

### 5. Contacts (`pages/contacts/ContactsPage.tsx`)

A list and a profile panel (spec 2026-09-28 §3). `/contacts/:id` chooses a
person; the filters live in the URL (`features/contacts/contactsParams.ts`).
State is in `customersSlice` (`fetchAllContacts`, `loadMoreContacts`,
`fetchContactById`, `fetchContactHistory`); the backend shapes are in
`features/contacts/contactsTypes.ts` and the words and tones in
`features/contacts/contactsFormat.ts`. `ContactsFrame` leaves a slot for the
Ask rail, filled by `ContactsAskLayout` (delivery 2, spec §4.4 — see "Ask
Alfred" above and `pages/contacts/ask/`): Contacts is the third Ask
surface, alongside the Dashboard and Organizations, in the shared
`pages/dashboard/ask` machinery (`AskProvider`, `AskRail`, `useAsk`,
`useCopilotThread`, `withFocus`, `originPath.ts`). With the rail open beside
the page, `ContactsPage` keeps two panes (list narrowed to 18rem, profile)
only from `xl`; between `md` and `xl` it collapses to one pane while the
rail is open. "Why this sentiment?" on `ContactProfile` reads the `draft`
context `AskDraftContext` provides (null outside `ContactsAskLayout`, so the
link disappears rather than disables itself).

**`components/contacts/`:**
- `ContactsToolbar.tsx` — summary line, search, organisation/account/sentiment/role filters, + Add
- `ContactList.tsx`, `ContactListItem.tsx` — the list, its states and Load more
- `ContactProfile.tsx`, `HistoryItems.tsx` — the chosen person, their sentiment and why, calls, emails and tickets
- `ContactFormModal.tsx`, `ContactRowActionsPopover.tsx` — shared with the account page

---

### 6. Copilot (`pages/copilot/`)

The Copilot is the AI intelligence layer of the platform — a conversational interface that has access to all cross-account data (calls, emails, tickets, Slack, CRM) and can answer complex CS questions in natural language.

| File | Role |
|---|---|
| `Index.tsx` | Entry/shell — manages view routing between Home / Chat / Cockpit |
| `HomeView.tsx` (13 KB) | Copilot landing page + Built-in Skills library |
| `ChatView.tsx` (5 KB) | Conversational AI response view |
| `CockpitView.tsx` (14 KB) | Deep analytics cockpit with charts |
| `CopilotSidebar.tsx` (6 KB) | Left sidebar — New Chat, Built-in Skills list, Chat History |

`components/copilot/CopilotRail` is the rail version used by Communications
and the Dashboard; history items show a dashboard `origin` tag.

#### Layout Structure

```
CopilotIndex
├── CopilotSidebar (left, collapsible)      ← Built-in Skills + Chat History
└── Main content area
      ├── Top tab bar: [Copilot] [Cockpit]
      ├── HomeView                          ← Prompt input + Skills grid (no active chat)
      └── ChatView                         ← AI response + floating prompt input
```

#### Built-in Skills

Pre-built AI workflows a CSM can run with one click. Scoped into four categories:

| Category | Skills |
|---|---|
| **Account** | Internal Business Review, Quick Start Brief, Overview of strategy to de-risk, Prep weekly customer sync, One liner update, Onboarding Status Report |
| **CSM** | CSM performance review |
| **Portfolio** | Onboarding Accounts Status |
| **Product** | Deep dive on product feedback, Features most requested by… |

Clicking a skill card expands it inline on the home view, showing the full pre-filled prompt template with `{Account}` / `{Organization}` variables highlighted in pink. The user can review then run it.

#### Key Copilot Capabilities

- **Cross-channel synthesis**: Copilot reads from calls (Call Sense), emails, tickets, and Slack threads across all accounts
- **Account-by-account deep dives**: "Why are these accounts at risk?" → returns per-account analysis with ARR, utilization %, NPS, verbatim customer quotes with channel attribution
- **Chat history persistence**: Prior conversations shown in sidebar (e.g. "Apple QBR Deck with Tables", "Focus Accounts for Risk and Growth", "Top 5 MRR Accounts Onboarding")
- **Variable input syntax**: Type `/` in the input box to add `{Account}` or `{Organization}` variables that scope the analysis
- **Response feedback**: Copy, thumbs up, thumbs down on every response

#### Current Implementation State

- **HomeView**: Fully implemented — greeting, prompt input, Built-in Skills grid (4 categories, 10 skills), skill card expand/collapse
- **ChatView**: Partially implemented — renders a static mock conversation output; input box is functional but doesn't connect to a real AI endpoint
- **CopilotSidebar**: Fully implemented — collapsible, shows Built-in Skills list + Chat History items (mock data matching production)
- **CockpitView**: Separate analytics view — implemented with charts/tables
- **Skill "Run" action**: Currently disabled (`disabled` button) — backend integration pending

---

### 7. Scenarios (`pages/scenarios/`)

Visual automation/workflow builder powered by **@xyflow/react** (React Flow).

| File | Role |
|---|---|
| `CreateScenario.tsx` | Main canvas page — manages node/edge state, drag-drop |
| `CustomNodes.tsx` | Custom node renderers (EntryNode, OperatorNode, ActionNode) |
| `CustomEdge.tsx` | Custom animated edge renderer with delete button |
| `BuilderSidebar.tsx` | Drag-and-drop node palette |
| `EditNodePane.tsx` | Right-side slide-in panel for configuring selected node |
| `ScenarioHeader.tsx` | Top bar with scenario name, save/publish actions |
| `types.ts` | TypeScript types: `ScenarioNodeData`, `ScenarioNodeDetail` |

**BuilderSidebar node palette:**
| Section | Nodes |
|---|---|
| Triggers | Run Now, Schedule, On Event |
| Operators | Wait, Conditional Wait, Condition, Filter, End |
| Actions | Assign Playbook, Create Task, Set Attribute, Send Email, Slack Message, Create Pipeline, MS Teams, Send Survey, Churn Entity |

**EditNodePane configured actions (as of latest build):**

| Node Label | Configuration Available |
|---|---|
| Send Email | Email service provider selector (multi-step tabs) |
| On Event | Tabbed (Trigger setup / Re-entry criteria) + 3 radio triggers + conditional attribute expansion |
| ↳ Change of attribute value | Attribute name selector, "Organization Enters" sub-radios |
| ↳ Based on specified value change | "If value changes from" + "to" multi-select dropdowns with Done button |
| Other nodes | Basic label/node details (placeholder) |

**On Event trigger logic:**
```
selectedEventTrigger state (default: '')
    ├── 'new_entity'    → Creation of new entity (no sub-form)
    ├── 'attribute'     → Change of attribute value
    │       └── selectedOrgEnters state (default: '')
    │               ├── 'value_change'      → On Value Change (no sub-form)
    │               ├── 'specified_change'  → shows "from/to" dropdowns
    │               │       └── isToDropdownOpen → animated dropdown with Done button
    │               └── 'percent_change'    → % change of value (no sub-form)
    └── 'status'        → Change of Entity Status (no sub-form)
```

---

### 8. Settings (`pages/settings/`)

Workspace settings, one grouped frame (WorkspaceSettingsLayout: four groups,
twelve items, a solid canvas). Every page renders `SettingsFrame`
(`components/ui/`), which mounts the page's `ToastProvider` (instant saves'
"Saved" with Undo, via `useInstantSave`) and `SettingsDraftScope` (typed
fields register with `useSettingsDraft`; one sticky save bar, the leave
guard, and `useSettingsDraftSave` for Enter). The layout provides
`SettingsLeaveSlot`, so its phone section picker navigates through the
page's leave guard.

| File | Role |
|---|---|
| `routes.tsx` | `settingsRoutes(stub?)`: the settings tree, the tabbed items, the old one-page redirects and the `/users`, `/integrations` redirects |
| `workspaceSettingsNav.ts` | `WORKSPACE_SETTINGS_NAV` (groups, items, tabs) and `visibleSettingsNav` |
| `SettingsTabsRoute.tsx` | A tabbed item's route element: provides the tab row `SettingsFrame` draws |
| `redirects.tsx` | `KeepLocation`: a redirect that keeps the query and hash |
| `GeneralSettingsPage.tsx`, `ownershipApi.ts` | Workspace identity and ownership transfer |
| `DefaultsPage.tsx`, `CurrencySection.tsx`, `LifecycleDefaultSection.tsx` | Currency with FX rates (a draft in the save bar: saving clears the rates); the default lifecycle stage (saved at once) |
| `SettingsPage.tsx` | Attributes: entity sub-tabs, `AttributesTabContent` (search, Filter, Download), `AttributesTable` |
| `attributeFilters.ts` | Filter state, filtering and the attributes CSV (`lib/csv.ts`) |
| `GlobalConfigSidebar.tsx` | Global configuration right panel |

---

### 9. Integrations (`pages/integrations/Integrations.tsx`)

Integration catalogue with cards for connecting external tools (HubSpot, Salesforce, Slack, etc.).
Each tool connection also carries `components/integrations/AgentAccess` (Read only / Can act; `features/connectors/agentAccess.ts` holds its sentences and `connectorsSlice` its `setConnectorAgents`).
Above it, `components/integrations/MailboxSection` is the person's own mailbox
(two-way Gmail delivery 1: `features/mail/mailSlice.ts` for the connection and
queued sync, `features/mail/mailText.ts` for every sentence, the hidden-images line included,
`features/mail/useMailboxPolling.ts` for the import and Sync now waits,
`features/mail/testMail.ts` as the tests' stub). The mailbox card also holds `components/integrations/MailboxSignature.tsx` (Outlook writes the signature, Gmail's is read only, IMAP shows none) with its words and `gmailSignatureText` in `features/mail/signature.ts`. The mailbox view's labels,
attachments and sandboxed HTML live beside it in `pages/communications/`
(`MailLabels`, `MailAttachments`, `MailHtmlBody` with `mailHtml.ts`,
`MailboxNotice`).

Under the mailbox card, `components/integrations/JiraLinkSection.tsx` is the person's own Jira link (round 2 D2): `features/connectors/jiraLink.ts` reads, starts and removes it, `jiraLinkText.ts` holds its sentences and the callback's outcome line (drawn by `Integrations.tsx`), and `testJiraLink.ts` is the tests' stub. A Slack connection's "Choose channels" panel is `components/integrations/SlackChannelsPanel.tsx` (D3), backed by `features/connectors/slackChannels.ts` (types, the list read and per-channel PATCH, the sentences, `scopeText`) and `testSlackChannels.ts` (the tests' stub); each channel's customer form is `pages/integrations/ChannelCustomerForm.tsx`, which now takes any subject (a `RecordStep` and "Any customer the message names"; `onSave` returns a refusal sentence or null), and `MatchDialog` shows the "Mentioned" chips for a Slack message. In the Work panel, `components/work/BundleStepText.tsx` draws a tool-blocked step's text read only, and `usePickList` takes `live` for Slack's channel search (with the server's `note`).

Two-way Gmail delivery 2 adds `features/mail/mailOptimistic.ts` (what an
action does to the screen before the server answers),
`features/mail/mailAttachments.ts` (attachments fetched with the session,
`cid:` images; the inline cache holds in-flight promises), and in
`pages/communications/` the conversation (`MailDetail`, `ThreadMessage`),
`LabelMenu` and `AttachmentViewer` (both portalled to `document.body`),
`MailBulkBar`, `MailSyncIssue`, `useMailKeys` and `dayOf` in `mailWho.ts`;
the frontend's mail sentences live in `features/mail/mailText.ts`; the
`MailboxActions.test.tsx` suite and `src/e2e/gmailActions.test.tsx` cover it.

Two-way Gmail delivery 3 adds writing: `features/mail/mailDrafts.ts` (the
draft, compose and search shapes and calls, `draftFailure`, the quote
split, recipients, the upload check, `mailDraftParam`),
`features/mail/draftSession.ts` (one draft's life as a plain class: the
prefill or the draft, the 2 s autosave with `revision`, the re-read while
Gmail is saving, `DRAFT_CHANGED`, uploads, send and discard, every write
through one promise chain) with `useDraftSession.ts`,
`features/mail/mailEditor.ts` (the editor's one call into
`document.execCommand`, and `cleanEditable`), and `apiUpload` in
`lib/apiClient.ts` (XHR, for upload progress). In `pages/communications/`:
`MailComposer` with `MailEditor`, `RecipientField`, `ComposeAttachments`
and `DraftRecordLine`, and `GmailSearchResults`; `MailboxView` holds the
composer (`compose` in the mailbox slice) and the search. `testMail.ts`
stubs the D3 routes and `XMLHttpRequest`; `MailboxWriting`, `MailboxDrafts`
and `GmailSearch` tests and `src/e2e/gmailWriting.test.tsx` cover it.

---

### 10. Pipelines (`pages/pipelines/List.tsx`, `Board.tsx`)

One book of opportunities or risks across organisations and accounts (spec
`docs/superpowers/specs/2026-09-30-pipelines-redesign-design.md`): the
portfolio design (tiles with an open-stage strip, URL filters, list items
with Part of and a date line, selection with bulk stage / priority /
department / date, export) and a stage Board whose moves PATCH the item. See
`docs/03-ui-ux-design.md` "Portfolio rows and board (Pipelines)".

### 11. Segments (`pages/segments/`)

Saved, rule-based groups of organisations, accounts or contacts (spec
`docs/superpowers/specs/2026-10-03-segments-design.md`), on backend
`services/segments`: the list, the builder with a live preview, and a
segment's page with tiles, Members (each kind's own rows, Pin and Keep out for
the owner) and Changes. Save as segment on the Organizations, Accounts and
Contacts lists opens the builder modal over the list, from its URL filters. Shared parts gained
optional props only: `AccountRow` `selectable`/`menu`, `ContactListItem`
`actions`, `MoveToMenu` `label`/`menuLabel`/`icon`, the toolbars'
`onSaveAsSegment`. See `docs/03-ui-ux-design.md` "Segments".

### 12. Surveys (`pages/surveys/`)

One standard question (NPS, CSAT or CES) emailed to the people at the
builder's own segment, each with a one-time link to the public form at
`/s/:token` (spec `docs/superpowers/specs/2026-10-03-surveys-design.md`), on
backend `services/surveys`. `/surveys` holds Sends and Logged scores (today's
`SurveysPage`, embedded; rows a send wrote are read-only); the builder is the
segment builder's modal (`BuilderDialog`, `RadioTile`, `SharingFields` with its
new `note`); the send page has tiles, Answers and Not answered; Survey these
sits on a segment's page. The hosted form reads no store and calls the API
with `accessToken: null, skipAuthRetry: true`; `lib/theme.ts` keeps it light.
See `docs/03-ui-ux-design.md` "Surveys".

### 13. Rules (`pages/rules/`, `pages/scenarios/ScenariosHome.tsx`)

Simple "when → then" rules on the owner's own segments (spec
`docs/superpowers/specs/2026-10-04-rules-design.md`), on backend
`services/rules`, run nightly as the owner. `/scenarios` holds Rules and the
Canvas (today's `ScenariosList`, unchanged); the builder is the segment
builder's modal (`BuilderDialog`, `RadioTile`, `SharingFields`, `RuleSentence`,
and Surveys' `SurveyPreview`, `useMySegments`, `RoleFields`, `SegmentOptions`);
a rule's page lists its nights, twice-filtered; its reviews wait on My work's
Approvals (`ReviewDecision`, shared with proposals); Automate sits on a segment's page. See
`docs/03-ui-ux-design.md` "Rules (Scenarios)".

### 14. Plans (`pages/plans/`)

Project Management (spec `docs/superpowers/specs/2026-10-04-plans-design.md`),
on backend `services/plans`: a plan is milestones and tasks on one
organisation or account, copied from a template. `/projects` is a List or a
Board (one read per column); New plan is the builder modal (`BuilderDialog`)
over the list or over a record's page; a plan's page is a timeline edited in
place; templates have their page and editor modal (`SharingFields`). Plan
tasks are ordinary tasks with a plan link, shown in the story; rules can
start a plan. See `docs/03-ui-ux-design.md` "Plans (Project Management)".

### 15. Campaigns (`pages/campaigns/`)

Owned, segment-targeted email (spec `docs/superpowers/specs/2026-10-04-campaigns-design.md`),
on backend `services/campaigns`: a campaign is a plain-text subject and body
with three merge fields, sent to one of the owner's segments through Surveys'
audience rules; each send is kept with its deliveries, twice-filtered.
`/campaigns` lists Mine and Shared with me; the editor is the builder modal
(`BuilderDialog`, `SharingFields`, Surveys' `RoleFields`, `SegmentOptions`,
`useMySegments`) with a live preview; a campaign's page lists its sends;
`/u/:token` unsubscribes without a session. Rules can send a campaign, with
or without review; contacts show their unsubscribe. See
`docs/03-ui-ux-design.md` "Campaigns".

---

## Component Dependency Graph (simplified)

```
App.tsx
  ├── ProtectedRoute (reads auth.isAuthenticated)
  ├── DashboardLayout
  │     ├── Sidebar (dispatches logout, reads auth.user)
  │     └── Navbar
  │
  ├── pages/dashboard/routes.tsx (dashboardRoutes) — areas.ts lists areas + sub-views
  │     ├── DashboardFrame → FilterNamesProvider + DashboardAskProvider (AskProvider) + DrillProvider, then [scroll area → AreaLayout …][AskRail][DrillPanel over the rail]
  │     ├── <Area>Container → shared/DashboardToolbar (sub-view switch + URL filters, useDashboardFilters)
  │     │     └── the view (tabs/<section>/ControlsView or a health-overview view) → charts/*, each reading useDrill() to open DrillPanel
  │     ├── shared/ — DashboardToolbar, useDashboardFilters (SHARED_KEYS), Kpi (button when given onDrill), Panel, DataState, chartPalette (ROLE)
  │     ├── drill/ — DrillContext/useDrill, DrillPanel (panel/sheet), DrillTargets, drillApi, rows.ts
  │     ├── ask/ — AskProvider/useAsk (shared by both surfaces), DashboardAskProvider, AskRail, useDashboardContext, filterNames
  │     └── redirects.tsx — Keep / LegacyRedirect for old /dashboard/advance/* links
  │
  ├── pages/organizations/Details.tsx  (portfolio row, /customers/{id}/, accounts, /organizations/{id}/story/)
  │     ├── OrganizationsFrame; components/organizations/detail/* (OrganizationHeader, HeaderTiles,
  │     │     AccountChips, DetailTabs, StoryTab → AttentionBlock, StoryToolbar, StoryStream, EmailThread, AddFlow, Sheet)
  │     ├── Details: detail/AccountsSection + portfolio/AccountDetails + detail/CustomerFacts + shared/AIAttributesPanel
  │     ├── Maps: components/canvas/MapsTab (shared with the account page)
  │     └── People, Deals & risks, Knowledge, Files: shared/ContactsTab, detail/DealsTab,
  │           CompanyViewTab + activity/HeadlinesTab, activity/FilesTab + activity/CallSenseTab
  │
  ├── pages/accounts/Details.tsx  (GET /accounts/portfolio/?ids=, /accounts/{id}/, /accounts/{id}/story/)
  │     ├── AccountsAskLayout (AskProvider, accounts surface, spec 2026-09-29 §3) → OrganizationsFrame (rail slot: AskRail, bleed)
  │     ├── components/accounts/detail/* (AccountHeader, AccountTiles, AccountDetailsTab, useAccount)
  │     ├── organizations/detail/* with an account scope (StoryTab, PeopleTab, DealsTab, FilesCallsTab, DetailTabs)
  │     ├── components/canvas/MapsTab (shared with the organisation page)
  │     └── shared/CustomObjectsTab, shared/OwnerTile, shared/AIAttributesPanel
  │
  ├── pages/organizations/List.tsx  (GET /organizations/portfolio/)
  │     ├── OrganizationsAskLayout (AskProvider, organizations surface) → OrganizationsFrame (rail slot: AskRail)
  │     └── components/organizations/portfolio/*
  │           ├── SummaryTiles, PortfolioToolbar (FiltersPanel, PinFieldsMenu), FilterChips
  │           ├── PortfolioSections → AccountRow (rowParts) + AccountDetails / AccountSheet
  │           └── SelectionBar (bulk via POST /organizations/bulk/)
  │
  ├── pages/organizations/Board.tsx  (GET /organizations/portfolio/, PATCH /customers/<id>/)
  │     ├── OrganizationsFrame; SummaryTiles, PortfolioToolbar, FilterChips (shared with the list)
  │     └── components/organizations/portfolio/PortfolioBoard → BoardColumn → BoardCard
  │           + AccountSidePanel / AccountSheet, useBoardMove (optimistic move), boardMove, useEndSentinel
  │
  ├── pages/accounts/List.tsx, Board.tsx  (GET /accounts/portfolio/, POST /accounts/bulk/, PATCH /customers/<cid>/accounts/<id>/)
  │     ├── AccountsAskLayout (AskProvider, accounts surface) → OrganizationsFrame (rail slot: AskRail); PortfolioKindContext = ACCOUNT_KIND around the page
  │     └── the Organizations portfolio components + accounts/portfolio/AccountPanels; AccountFormModal (edit, add)
  │
  ├── pages/copilot/Index.tsx
  │     ├── HomeView, ChatView, CockpitView
  │     └── CopilotSidebar
  │
  └── pages/scenarios/CreateScenario.tsx
        ├── BuilderSidebar
        ├── ScenarioHeader
        ├── CustomNodes (EntryNode, OperatorNode, ActionNode)
        ├── CustomEdge
        └── EditNodePane (reads/dispatches local state for On Event form)
```

---

## Adding a New Page — Checklist

1. Create `src/pages/<domain>/MyPage.tsx`
2. Add route in `src/App.tsx` inside the `DashboardLayout` block
3. Add a `NavItem` in `src/components/layout/Sidebar.tsx` with the correct `to` path
4. If it needs mock data, create `src/components/<domain>/myData.ts`
5. If it needs Redux state, create `src/features/<domain>/<domain>Slice.ts` and register in `src/store.ts`
6. Add unit + integration + end-to-end tests — see the `testing` skill.

---

## Adding a New Activity Tab — Checklist (dead: `ActivityFeed` is unused)

**`ActivityFeed` is not on any route any more.** Both detail pages (an
organization's and an account's) now use the Story tab instead (see "Account
page" above, and docs/04-app-flow.md §4.2 step 5 / §4.3 step 6 / §4.4). This
checklist is kept for the sweep PR that deletes `ActivityFeed`,
`PinnedAttributes` and the other modules the account page's delivery
retired (spec 2026-09-29 §2.10, "Removed"); do not add a new tab through it.

To add a new record kind to the Story instead: give it a `StoryKind` and, if
it can be created inline, an `AddKind` (`src/features/organizations/
storyKinds.ts`), a row in `StoryItemRow.tsx`, and wire its backend shape into
`storyApi.ts`. See `src/components/organizations/detail/StoryTab.tsx` and
`StoryToolbar.tsx`.

<details><summary>The old checklist, for reference until the sweep PR</summary>

1. Create `src/components/organizations/activity/MyTab.tsx` — follows `{ entityId }` prop pattern
2. Export it from `src/components/organizations/activity/index.ts`
3. Register it in `src/components/shared/ActivityFeed.tsx` in the `TABS` array and the `renderContent()` switch
4. Add unit + integration tests — see the `testing` skill.

</details>

---

## Adding a New Chart to a Dashboard — Checklist

1. Create the chart in `src/pages/dashboard/tabs/<section>/charts/`
2. Use **Recharts** with standardized donut params: `innerRadius={45}` `outerRadius={60}` to prevent label clipping
3. Import and place it in the appropriate `ControlsView.tsx`
4. If a segment can name the accounts behind it and the list it reads is
   complete (see `pages/dashboard/drill/` above), give it a `DrillTargets`
   row so a keyboard user gets the same drill a pointer click does
5. Add a unit test for the chart component — see the `testing` skill.

---

## Known Stubs / Not Yet Implemented

| Route | Status |
|---|---|
| `/communications` | No route defined |
| `/sfdc`, `/feedbacks` | No route defined |
| `/canvas` | No route defined |
| `/lifecycle` | No route defined (`/health` redirects to `/dashboard/health/distribution`) |
| `/dashboard/custom`, `/dashboard/advance/*` | Redirect to the new areas (`redirects.tsx`) |

---

## Data Flow Summary

```
User Action
    │
    ▼
React Component (page/component)
    │
    ├── Local state (useState) for UI-only state
    │       Examples: activeFilter (health donut), selectedCall (CallSense),
    │                 selectedEventTrigger (EditNodePane), openAccordions, etc.
    │
    ├── Redux dispatch()
    │       ├── authSlice → login/logout/refreshSession → lib/apiClient.ts → revenact-backend
    │       │       (real HTTP now — see below)
    │       └── tasksSlice → addTask (triggered from CallSense AI actions)
    │
    └── Mock data files (*.ts) for table/list/chart data
            └── Imported directly — no API calls
```

> **Note:** Auth (`features/auth/`) is the one feature wired to the real
> `revenact-backend` — everything else still has no real backend. All
> other data is statically imported from mock data files (`tableData.ts`,
> `activityData.ts`, etc.). As each feature gets ported, it moves from
> this mock-data path to the same `apiClient.ts` pattern auth uses.
