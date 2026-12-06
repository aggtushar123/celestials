// One-click demo seats for a prototype link (backend
// services/accounts/demo_login.py). The backend answers 404 unless
// DEMO_LOGIN_EMAILS is set, and this page then shows no seats.
import { apiFetch } from '../../lib/apiClient';

export interface DemoSeat {
  email: string;
  name: string;
  /** The seat's role name ("Admin", "CSM", ...), or "" when it has none. */
  role: string;
}

/** The seats to offer, or none when the feature is off or unreachable. */
export async function fetchDemoSeats(): Promise<DemoSeat[]> {
  try {
    const seats = await apiFetch<DemoSeat[]>('/auth/demo-accounts/', {
      accessToken: null,
      skipAuthRetry: true,
    });
    return Array.isArray(seats) ? seats : [];
  } catch {
    return [];
  }
}
