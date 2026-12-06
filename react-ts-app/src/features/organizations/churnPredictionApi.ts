// GET /api/v1/churn-predictions/<customer_id>/ (backend services/warehouse):
// the workspace's own BigQuery ML churn model's latest reading. `prediction`
// is null until the workspace has enough churn history for a model.
import { apiFetch } from '../../lib/apiClient';

export interface ChurnDriver {
  feature: string;
  /** Display name, from the server; never show `feature`. */
  label: string;
  /** Signed; explains the model's predicted class (churn when probability >= 0.5). */
  attribution: number;
}

export interface ChurnPrediction {
  probability: number;
  as_of: string;
  scored_at: string;
  drivers: ChurnDriver[];
  model: { roc_auc: number | null; training_rows: number; churned_rows: number };
}

export interface ChurnPredictionResponse {
  customer_id: number;
  prediction: ChurnPrediction | null;
}

export function fetchChurnPrediction(customerId: number): Promise<ChurnPredictionResponse> {
  return apiFetch<ChurnPredictionResponse>(`/churn-predictions/${customerId}/`);
}

/** Whether a driver pushes the reading toward churn. Attributions explain the
 *  predicted class, so for a "stays" prediction the sign flips. */
export function raisesRisk(driver: ChurnDriver, probability: number): boolean {
  return probability >= 0.5 ? driver.attribution > 0 : driver.attribution < 0;
}
