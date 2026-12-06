/**
 * The shapes `/api/v1/health/` sends.
 *
 * Mirrors the binding contract in
 * `revenact-backend-main/docs/superpowers/plans/2026-10-27-health-rubric-api.md`
 * and the `## health` section of `docs/API_CONTRACTS.md`. Where the contract
 * sends a decimal it is a **string** here, not a number: these are exact
 * tenths the server rounded, and parsing them into JavaScript floats to add
 * them up is how a breakdown stops summing to its own headline.
 *
 * Keys the backend added after this file was written are optional, so an older
 * server does not make a screen crash — it makes a line not render.
 */

/** Which record type a scorecard scores. Accounts since delivery 2. */
export type RubricAppliesTo = 'organization' | 'account';

/** What a rubric does with a component that has no data (spec HR-5). */
export type WhenMissing = 'exclude' | 'zero' | 'neutral';

/** A rubric with no published version never scores anything. */
export type RubricStatus = 'draft' | 'published';

export type HealthBand = 'good' | 'average' | 'poor';

/** One threshold an admin may move on one component. */
export interface CatalogueSettingField {
  key: string;
  label: string;
  type: 'integer';
  default: number;
  min: number;
  max: number;
}

/** One thing a scorecard can be made of. Served from code, not the database. */
export interface CatalogueEntry {
  key: string;
  label: string;
  description: string;
  applies_to: RubricAppliesTo[];
  /** A decimal string: what the editor pre-fills when this is switched on. */
  default_weight: string;
  default_enabled: boolean;
  /**
   * False keeps the row visible and unusable. `ces` ships this way while its
   * polarity is unconfirmed — a hidden entry is a decision nobody is
   * reminded of, so FD-3 renders it disabled with its reason.
   */
  available: boolean;
  unavailable_reason: string;
  settings: CatalogueSettingField[];
}

/** One choice of a closed list a module is built from. */
export interface ModuleOption {
  value: string;
  label: string;
}

/** What a module measures, with the bounds of its two thresholds. */
export interface ModuleMeasure extends ModuleOption {
  unit: string;
  min: number;
  max: number;
}

/**
 * A module's whole definition, as its component's `settings` carry it
 * (live health, delivery 3). `flag` only for `flagged`; no `window_days`
 * for `days_since_last`.
 */
export interface ModuleSettings {
  name: string;
  source: string;
  kind: string;
  measure: string;
  flag?: string;
  window_days?: number;
  bad_at: number;
  good_at: number;
}

/** A ready-made module one of the workspace's connectors brings. */
export interface ModulePreset {
  key: string;
  label: string;
  description: string;
  default_weight: string;
  settings: ModuleSettings;
  available: boolean;
  unavailable_reason: string;
}

/** What a workspace can build its own components from. */
export interface ModuleCatalogue {
  key_prefix: string;
  horizon_days: number;
  name_max: number;
  sources: (ModuleOption & { connected: boolean })[];
  kinds: ModuleOption[];
  flags: ModuleOption[];
  measures: ModuleMeasure[];
  presets: ModulePreset[];
}

export interface CatalogueResponse {
  components: CatalogueEntry[];
  /** Absent from a server older than delivery 3. */
  modules?: ModuleCatalogue | null;
}

/** A catalogue component's thresholds are numbers; a module's definition
 *  also carries its name and closed choices. */
export type SettingValue = number | string;

/** Where Good starts and where Average starts, on the fixed 0–10 scale. */
export interface RubricBands {
  good_min: string;
  average_min: string;
}

export interface RubricSegmentRef {
  id: number;
  name: string;
}

export interface RubricVersionSummary {
  number: number;
  published_at: string;
  /** Null for the scorecard the product shipped with: nobody chose it. */
  published_by: string | null;
  note: string;
}

/** One component of a rubric, as the API reports it. */
export interface RubricComponentRow {
  key: string;
  /**
   * The frozen label on a published version, the catalogue's on a working
   * row. Read from the response and never from a local constant, so renaming
   * a catalogue entry cannot rewrite what a stored breakdown said.
   */
  label: string;
  /** Always true: a stored row *is* an enabled one. See the contract. */
  enabled: boolean;
  weight: string;
  /** This weight as a percentage of the enabled total, to one decimal. */
  share: number;
  when_missing: WhenMissing;
  settings: Record<string, SettingValue>;
  position: number;
}

/** The list row. */
export interface RubricSummary {
  id: number;
  name: string;
  applies_to: RubricAppliesTo;
  segment: RubricSegmentRef | null;
  priority: number;
  is_default: boolean;
  is_archived: boolean;
  status: RubricStatus;
  latest_version: RubricVersionSummary | null;
  has_unpublished_changes: boolean;
  bands: RubricBands;
}

/** The detail: the list row plus the working definition. */
export interface RubricDetail extends RubricSummary {
  components: RubricComponentRow[];
}

export interface RubricListResponse {
  count: number;
  results: RubricSummary[];
}

/** One entry of the history, with its components as frozen. */
export interface RubricVersionDetail extends RubricVersionSummary {
  bands: RubricBands;
  components: RubricComponentRow[];
}

export interface RubricVersionsResponse {
  count: number;
  results: RubricVersionDetail[];
}

/** One record the preview says would move. */
export interface PreviewMover {
  id: number;
  name: string;
  before: string;
  after: string;
  before_band: HealthBand;
  after_band: HealthBand;
  /** Signed, e.g. "-1.7". */
  change: string;
}

export type BandCounts = Record<HealthBand, number>;

export interface PreviewResponse {
  /** `scored` + `overridden_excluded` + `unscorable` is the resolved set. */
  scored: number;
  /** Carrying a manual override: publishing will not move them (HR-9). */
  overridden_excluded: number;
  /** Every component unmeasurable — a configuration mistake, not an empty book. */
  unscorable: number;
  distribution: { before: BandCounts; after: BandCounts };
  moved: { up: number; down: number; unchanged: number };
  /** The twenty largest absolute changes the caller may open. */
  movers: PreviewMover[];
  /**
   * Movers the caller may **not** open, counted and never named.
   * `manage_health_rubric` is not `view_all_accounts`, so an editor can be
   * entitled to the figures without being entitled to the names. Optional:
   * an older server does not send it.
   */
  movers_hidden?: number;
}

export interface PublishResponse {
  version: RubricVersionSummary;
  recomputed: number;
  overrides_kept: number;
}

/** The `health_rubric` block on an Organization. Null has two meanings — see FD-9. */
export interface RecordRubricRef {
  id: number;
  name: string;
  version: number;
}

/** Bodies the editor sends. */
export interface RubricCreateBody {
  name: string;
  applies_to: RubricAppliesTo;
  segment?: number | null;
  priority?: number;
}

export interface RubricUpdateBody {
  name?: string;
  segment?: number | null;
  priority?: number;
  bands?: RubricBands;
}

/** One row of `PUT .../components/`. The set is replaced wholesale (HRA-4). */
export interface ComponentWriteRow {
  key: string;
  weight: string;
  when_missing?: WhenMissing;
  settings?: Record<string, SettingValue>;
  position?: number;
}
