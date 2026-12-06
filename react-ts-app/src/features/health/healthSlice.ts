import { createSlice, createAsyncThunk } from '@reduxjs/toolkit';
import type { PayloadAction } from '@reduxjs/toolkit';
import { apiFetch, ApiError } from '../../lib/apiClient';
import type { CurrencyCode } from '../auth/authSlice';
import { toHealthDataRows } from './toHealthDataRow';
import type { CustomerHealthApiResponse } from './toHealthDataRow';
import type {
  CatalogueEntry,
  CatalogueResponse,
  ModuleCatalogue,
  ComponentWriteRow,
  PreviewResponse,
  PublishResponse,
  RubricAppliesTo,
  RubricCreateBody,
  RubricDetail,
  RubricListResponse,
  RubricSummary,
  RubricUpdateBody,
  RubricVersionDetail,
  RubricVersionsResponse,
} from './rubricTypes';
import type { HealthDataRow } from './types';

/**
 * The Health Overview dashboard's own state.
 *
 * One fetch serves all four tabs — Triage, Divergence, Movement and Controls
 * read the same book differently rather than needing different data, so a
 * fetch per tab would pull the same rows four times. The thunk-per-fetch shape
 * follows customersSlice.ts.
 */

interface HealthState {
  rows: HealthDataRow[];
  isLoading: boolean;
  error: string | null;
  /** How many months of history the server actually returned. */
  historyMonths: number;
  /** True when the book was larger than the endpoint's cap. The tabs say so
   *  rather than charting a partial book as though it were the whole one. */
  truncated: boolean;
  /** Null until the first successful load. */
  loadedAt: string | null;
  /** The currency every row's `arr` is denominated in — the organisation's own
   *  reporting currency, per the backend's conversion. */
  currency: CurrencyCode;
  /** Rows whose ARR couldn't be converted into it. The Renewal tab names this
   *  rather than quietly totalling a partial book. */
  unconvertedCount: number;
  /**
   * The bar's three filters. Null is "All".
   *
   * Here rather than in the container's own React state because all five tabs
   * have to honour them, and they read their rows through one hook. State the
   * hook can see is state a tab cannot forget to apply — a filter that silently
   * doesn't apply on one of five tabs is worse than no filter at all.
   *
   * They survive a tab switch on purpose: narrowing to one CSM and then moving
   * from Triage to Movement is one thought, not two.
   */
  filters: HealthFilters;

  // --- Scorecards (Settings › Health scoring) ---
  /** The catalogue, served from backend code. Empty until first fetched. */
  catalogue: CatalogueEntry[];
  /** What modules can be built from; null until fetched, or on an older server. */
  moduleCatalogue: ModuleCatalogue | null;
  rubrics: RubricSummary[];
  rubricsLoading: boolean;
  /** The scorecard open in the editor. */
  rubric: RubricDetail | null;
  rubricLoading: boolean;
  /** A refusal from any scorecard read or write — the server's own sentence. */
  rubricError: string | null;
  /** The last successful preview, and when. Null means Publish stays disabled. */
  preview: PreviewResponse | null;
  previewedAt: string | null;
  previewLoading: boolean;
  previewError: string | null;
  /** Version history, keyed by rubric id. */
  versions: Record<number, RubricVersionDetail[]>;
}

/**
 * Owner / lifecycle stage / account, each a key off `HealthDataRow`.
 *
 * Keys, never labels — an owner's name, a stage's display text and a company's
 * name are all things people rename, and a filter keyed on one of those merges
 * or loses a book the day it changes. See `ownerKey`/`lifecycleKey` on the row.
 */
export interface HealthFilters {
  /** `HealthDataRow.ownerKey` — an owner id, or 'unassigned'. */
  owner: string | null;
  /** `HealthDataRow.lifecycleKey`, e.g. 'customer_active'. */
  lifecycle: string | null;
  /** `HealthDataRow.id` — one company. */
  account: string | null;
}

export const NO_FILTERS: HealthFilters = { owner: null, lifecycle: null, account: null };

/** How each filter finds its value on a row. One place, so the dropdown that
 *  offers a value and the predicate that applies it can't disagree. */
export const FILTER_KEYS: Record<keyof HealthFilters, (row: HealthDataRow) => string> = {
  owner: (row) => row.ownerKey,
  lifecycle: (row) => row.lifecycleKey,
  account: (row) => row.id,
};

/**
 * Broadest to narrowest. A whole CSM's book, then a stage within it, then one
 * company — which is the order someone narrows by, and the order that decides
 * two things elsewhere: which dropdown is filtered by which (see
 * `filterOptions`), and which filter gives way when two contradict.
 */
export const FILTER_ORDER = ['owner', 'lifecycle', 'account'] as const;

export function matchesFilters(row: HealthDataRow, filters: HealthFilters): boolean {
  return (Object.keys(FILTER_KEYS) as (keyof HealthFilters)[]).every(
    (key) => filters[key] === null || FILTER_KEYS[key](row) === filters[key]
  );
}

/**
 * Drop any filter that would select nothing from `rows`.
 *
 * Two things need this. A refreshed book may no longer contain the CSM or the
 * company being filtered by — someone left, an account was reassigned or
 * archived. And narrowing by owner can strand an account filter on a company
 * that owner doesn't hold.
 *
 * Either way the alternative is every tab going empty with a name still on the
 * chip and nothing on screen saying that the *filter*, not the book, is what
 * emptied them. Applied narrowest-first: an account filter is dropped before
 * the owner filter that contradicts it, because the broader one is the choice
 * the user just made.
 */
export function pruneFilters(rows: HealthDataRow[], filters: HealthFilters): HealthFilters {
  const pruned = { ...filters };

  for (const key of [...FILTER_ORDER].reverse()) {
    if (pruned[key] === null) continue;
    const survives = rows.some((row) => matchesFilters(row, { ...pruned, [key]: pruned[key] }));
    if (!survives) pruned[key] = null;
  }

  return pruned;
}

/**
 * Exported so a test can spread it instead of restating every field.
 *
 * It used to be private, and the test helpers each built their own partial
 * `HealthState` by hand — which meant adding a field to this slice broke four
 * files that had nothing to do with the change. Spreading this makes a new
 * field free for every existing test and still type-checked.
 */
export const initialHealthState: HealthState = {
  rows: [],
  isLoading: false,
  error: null,
  historyMonths: 0,
  truncated: false,
  loadedAt: null,
  // A placeholder until the first load, not a claim: nothing renders money
  // before `loadedAt` is set.
  currency: 'USD',
  unconvertedCount: 0,
  filters: NO_FILTERS,
  catalogue: [],
  moduleCatalogue: null,
  rubrics: [],
  rubricsLoading: false,
  rubric: null,
  rubricLoading: false,
  rubricError: null,
  preview: null,
  previewedAt: null,
  previewLoading: false,
  previewError: null,
  versions: {},
};

interface HealthPayload {
  rows: HealthDataRow[];
  historyMonths: number;
  truncated: boolean;
  currency: CurrencyCode;
  unconvertedCount: number;
}

export const fetchHealthOverview = createAsyncThunk<
  HealthPayload,
  { historyMonths?: number } | void,
  { rejectValue: string }
>('health/fetchHealthOverview', async (options, { rejectWithValue }) => {
  const months = options && 'historyMonths' in options ? options.historyMonths : undefined;
  const query = months ? `?history_months=${months}` : '';
  try {
    const data = await apiFetch<CustomerHealthApiResponse>(`/customers/health/${query}`);
    return {
      rows: toHealthDataRows(data.results),
      historyMonths: data.history_months,
      truncated: data.truncated,
      currency: data.currency,
      unconvertedCount: data.unconverted_count,
    };
  } catch (err) {
    const message = err instanceof ApiError ? err.message : 'Could not load account health.';
    return rejectWithValue(message);
  }
});

// --- Scorecards (Settings › Health scoring) --------------------------------
//
// In this slice rather than a new one, as the plan says: both halves are "the
// health of the book", the dashboard reads scores and this edits what a score
// means, and two slices would mean two places to remember when the editor
// should invalidate what the dashboard is showing.
//
// Every thunk takes the same shape as `fetchHealthOverview`: a refusal becomes
// `rejectWithValue(message)` and lands as state. The editor shows the server's
// own sentence — it knows refusals this UI does not, and paraphrasing a 400
// into "Something went wrong" is how an admin ends up stuck.

/** The server's sentence for a refusal, or a fallback that names the action. */
function refusalFrom(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export const fetchCatalogue = createAsyncThunk<CatalogueResponse, void, { rejectValue: string }>(
  'health/fetchCatalogue',
  async (_void, { rejectWithValue }) => {
    try {
      return await apiFetch<CatalogueResponse>('/health/catalogue/');
    } catch (err) {
      return rejectWithValue(refusalFrom(err, 'Could not load the scorecard catalogue.'));
    }
  },
);

export const fetchRubrics = createAsyncThunk<
  RubricSummary[],
  { includeArchived?: boolean; appliesTo?: RubricAppliesTo } | void,
  { rejectValue: string }
>('health/fetchRubrics', async (options, { rejectWithValue }) => {
  const query = new URLSearchParams();
  // One record type per tab: the list is read in resolution order, and the
  // two types never compete, so mixing them would make that order meaningless.
  if (options?.appliesTo) query.set('applies_to', options.appliesTo);
  if (options?.includeArchived) query.set('include_archived', 'true');
  const search = query.toString();
  try {
    const data = await apiFetch<RubricListResponse>(`/health/rubrics/${search ? `?${search}` : ''}`);
    return data.results;
  } catch (err) {
    return rejectWithValue(refusalFrom(err, 'Could not load the scorecards.'));
  }
});

export const fetchRubric = createAsyncThunk<RubricDetail, number, { rejectValue: string }>(
  'health/fetchRubric',
  async (id, { rejectWithValue }) => {
    try {
      return await apiFetch<RubricDetail>(`/health/rubrics/${id}/`);
    } catch (err) {
      return rejectWithValue(refusalFrom(err, 'Could not load that scorecard.'));
    }
  },
);

export const createRubric = createAsyncThunk<RubricDetail, RubricCreateBody, { rejectValue: string }>(
  'health/createRubric',
  async (body, { rejectWithValue }) => {
    try {
      return await apiFetch<RubricDetail>('/health/rubrics/', {
        method: 'POST',
        body,
      });
    } catch (err) {
      return rejectWithValue(refusalFrom(err, 'Could not create the scorecard.'));
    }
  },
);

export const saveRubric = createAsyncThunk<
  RubricDetail,
  { id: number; body: RubricUpdateBody },
  { rejectValue: string }
>('health/saveRubric', async ({ id, body }, { rejectWithValue }) => {
  try {
    return await apiFetch<RubricDetail>(`/health/rubrics/${id}/`, {
      method: 'PATCH',
      body,
    });
  } catch (err) {
    return rejectWithValue(refusalFrom(err, 'Could not save the scorecard.'));
  }
});

/** The working set, replaced wholesale (HRA-4) — never patched per row. */
export const saveComponents = createAsyncThunk<
  RubricDetail,
  { id: number; components: ComponentWriteRow[] },
  { rejectValue: string }
>('health/saveComponents', async ({ id, components }, { rejectWithValue }) => {
  try {
    return await apiFetch<RubricDetail>(`/health/rubrics/${id}/components/`, {
      method: 'PUT',
      body: { components },
    });
  } catch (err) {
    return rejectWithValue(refusalFrom(err, 'Could not save the components.'));
  }
});

export const previewRubric = createAsyncThunk<PreviewResponse, number, { rejectValue: string }>(
  'health/previewRubric',
  async (id, { rejectWithValue }) => {
    try {
      return await apiFetch<PreviewResponse>(`/health/rubrics/${id}/preview/`, {
        method: 'POST',
        body: {},
      });
    } catch (err) {
      return rejectWithValue(refusalFrom(err, 'Could not preview the change.'));
    }
  },
);

export const publishRubric = createAsyncThunk<
  PublishResponse,
  { id: number; note?: string },
  { rejectValue: string }
>('health/publishRubric', async ({ id, note }, { rejectWithValue }) => {
  try {
    return await apiFetch<PublishResponse>(`/health/rubrics/${id}/publish/`, {
      method: 'POST',
      body: note ? { note } : {},
    });
  } catch (err) {
    return rejectWithValue(refusalFrom(err, 'Could not publish the scorecard.'));
  }
});

export const archiveRubric = createAsyncThunk<number, number, { rejectValue: string }>(
  'health/archiveRubric',
  async (id, { rejectWithValue }) => {
    try {
      await apiFetch<void>(`/health/rubrics/${id}/`, { method: 'DELETE' });
      return id;
    } catch (err) {
      return rejectWithValue(refusalFrom(err, 'Could not archive the scorecard.'));
    }
  },
);

export const fetchVersions = createAsyncThunk<
  { id: number; versions: RubricVersionDetail[] },
  number,
  { rejectValue: string }
>('health/fetchVersions', async (id, { rejectWithValue }) => {
  try {
    const data = await apiFetch<RubricVersionsResponse>(`/health/rubrics/${id}/versions/`);
    return { id, versions: data.results };
  } catch (err) {
    return rejectWithValue(refusalFrom(err, 'Could not load the version history.'));
  }
});

export const healthSlice = createSlice({
  name: 'health',
  initialState: initialHealthState,
  reducers: {
    /**
     * Forget the last preview.
     *
     * FD-2: a preview is evidence about the working set it ran against, so any
     * edit after it invalidates it and Publish goes back to disabled. Kept in
     * the store rather than in the editor's own state because the editor
     * unmounts when a drawer opens over it, and a preview surviving that is
     * exactly the stale evidence this is meant to prevent.
     */
    clearPreview(state) {
      state.preview = null;
      state.previewedAt = null;
    },
    clearRubricError(state) {
      state.rubricError = null;
    },
    setHealthFilter(
      state,
      action: PayloadAction<{ key: keyof HealthFilters; value: string | null }>
    ) {
      const next = { ...state.filters, [action.payload.key]: action.payload.value };
      // Pruned on every change, not only on refresh: picking an owner who
      // doesn't hold the account currently filtered to would otherwise empty
      // the dashboard with both chips looking perfectly reasonable.
      state.filters = pruneFilters(state.rows, next);
    },
    /** Set all three filters exactly as given — no pruning. The Health
     *  container copies the URL in with this: pruning here against rows that
     *  may not have loaded yet (a deep link on a cold load) dropped every
     *  filter to null while the URL still carried it. Contradictions are
     *  resolved in the URL instead, once rows exist (see the container). */
    replaceHealthFilters(state, action: PayloadAction<HealthFilters>) {
      state.filters = { ...action.payload };
    },
    clearHealthFilters(state) {
      state.filters = NO_FILTERS;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchHealthOverview.pending, (state) => {
        state.isLoading = true;
        state.error = null;
      })
      .addCase(fetchHealthOverview.fulfilled, (state, action) => {
        state.isLoading = false;
        state.rows = action.payload.rows;
        state.historyMonths = action.payload.historyMonths;
        state.truncated = action.payload.truncated;
        state.currency = action.payload.currency;
        state.unconvertedCount = action.payload.unconvertedCount;
        state.filters = pruneFilters(action.payload.rows, state.filters);
        state.loadedAt = new Date().toISOString();
      })
      .addCase(fetchHealthOverview.rejected, (state, action) => {
        state.isLoading = false;
        // Previously loaded rows are kept: a failed refresh shouldn't blank a
        // dashboard the user is reading.
        state.error = action.payload ?? 'Could not load account health.';
      })
      // --- Scorecards ---
      .addCase(fetchCatalogue.fulfilled, (state, action) => {
        state.catalogue = action.payload.components;
        state.moduleCatalogue = action.payload.modules ?? null;
      })
      .addCase(fetchRubrics.pending, (state) => {
        state.rubricsLoading = true;
        state.rubricError = null;
      })
      .addCase(fetchRubrics.fulfilled, (state, action) => {
        state.rubricsLoading = false;
        state.rubrics = action.payload;
      })
      .addCase(fetchRubrics.rejected, (state, action) => {
        state.rubricsLoading = false;
        state.rubricError = action.payload ?? 'Could not load the scorecards.';
      })
      .addCase(fetchRubric.pending, (state) => {
        state.rubricLoading = true;
        state.rubricError = null;
      })
      .addCase(fetchRubric.fulfilled, (state, action) => {
        state.rubricLoading = false;
        state.rubric = action.payload;
        // A fresh load starts a new edit session, so last session's preview is
        // not evidence about this one (FD-2).
        state.preview = null;
        state.previewedAt = null;
      })
      .addCase(fetchRubric.rejected, (state, action) => {
        state.rubricLoading = false;
        state.rubricError = action.payload ?? 'Could not load that scorecard.';
      })
      .addCase(previewRubric.pending, (state) => {
        state.previewLoading = true;
        state.previewError = null;
      })
      .addCase(previewRubric.fulfilled, (state, action) => {
        state.previewLoading = false;
        state.preview = action.payload;
        state.previewedAt = new Date().toISOString();
      })
      .addCase(previewRubric.rejected, (state, action) => {
        state.previewLoading = false;
        state.previewError = action.payload ?? 'Could not preview the change.';
        // A failed preview must not leave Publish enabled, so the evidence is
        // cleared rather than left as whatever ran last.
        state.preview = null;
        state.previewedAt = null;
      })
      .addCase(publishRubric.fulfilled, (state) => {
        // The rubric is re-fetched by the editor afterwards; what matters here
        // is that the session starts again from nothing published-pending.
        state.preview = null;
        state.previewedAt = null;
      })
      .addCase(fetchVersions.fulfilled, (state, action) => {
        state.versions[action.payload.id] = action.payload.versions;
      })
      // Every write refusal lands in one place. The editor shows the server's
      // own sentence verbatim rather than inventing one of its own.
      .addMatcher(
        (action): action is { type: string; payload?: string } =>
          [
            createRubric.rejected.type,
            saveRubric.rejected.type,
            saveComponents.rejected.type,
            publishRubric.rejected.type,
            archiveRubric.rejected.type,
            fetchVersions.rejected.type,
          ].includes(action.type),
        (state, action) => {
          state.rubricError = action.payload ?? 'That change was refused.';
        },
      )
      .addMatcher(
        (action): action is { type: string; payload: RubricDetail } =>
          [createRubric.fulfilled.type, saveRubric.fulfilled.type, saveComponents.fulfilled.type].includes(
            action.type,
          ),
        (state, action) => {
          state.rubric = action.payload;
          state.rubricError = null;
        },
      );
  },
});

export const { setHealthFilter, replaceHealthFilters, clearHealthFilters, clearPreview, clearRubricError } =
  healthSlice.actions;

export default healthSlice.reducer;
