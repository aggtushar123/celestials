import { useEffect, useState } from 'react';
import { formatDate } from '../../../features/customers/formatters';
import {
  fetchChurnPrediction,
  raisesRisk,
  type ChurnPrediction,
} from '../../../features/organizations/churnPredictionApi';
import { NUM, TYPE } from '../../ui';

/** The workspace churn model's reading, under the health components.
 *
 *  **Renders nothing** while it loads, when it fails, and when there is no
 *  prediction (a workspace without enough churn history has no model). It is
 *  a second opinion beside the health score, not part of it: a skeleton or an
 *  error line here on every record would be noise for most workspaces. */
export function ChurnModelReadout({ customerId }: { customerId: number }) {
  // Keyed by the organization it is for, so a reading never shows on the
  // next organization's page while that one's request is in flight.
  const [reading, setReading] = useState<{ customerId: number; prediction: ChurnPrediction | null } | null>(null);

  useEffect(() => {
    let live = true;
    fetchChurnPrediction(customerId)
      .then((body) => {
        if (live) setReading({ customerId, prediction: body.prediction });
      })
      .catch(() => {
        // Supplementary: the breakdown above stands on its own.
      });
    return () => {
      live = false;
    };
  }, [customerId]);

  const prediction = reading?.customerId === customerId ? reading.prediction : null;
  if (!prediction) return null;

  const percent = Math.round(prediction.probability * 100);
  const { model } = prediction;
  const auc = model.roc_auc == null ? null : model.roc_auc.toFixed(2);
  return (
    <section aria-label="Churn model" className="mt-3 border-t border-line pt-3">
      <p className={TYPE.body}>
        Churn model: <span className={`${NUM} font-semibold`}>{percent}%</span> chance of churning in the next 90 days
      </p>
      {prediction.drivers.length ? (
        <ul className="mt-1.5 flex flex-col gap-0.5">
          {prediction.drivers.map((driver) => (
            <li key={driver.feature} className={TYPE.bodyMuted}>
              {driver.label} · {raisesRisk(driver, prediction.probability) ? 'raises risk' : 'lowers risk'}
            </li>
          ))}
        </ul>
      ) : null}
      <p className={`mt-2 ${TYPE.meta}`}>
        Learned from this workspace's own history: <span className={NUM}>{model.training_rows}</span> organization-months,{' '}
        <span className={NUM}>{model.churned_rows}</span> before a churn
        {auc ? (
          <>
            {' · '}AUC <span className={NUM}>{auc}</span>
          </>
        ) : null}
        {' · '}as of {formatDate(prediction.as_of)}
      </p>
    </section>
  );
}
