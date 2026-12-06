// Whether to offer the microphone (backend `GET /api/v1/voice/`).
import { apiFetch } from '../../lib/apiClient';

export interface VoiceStatus {
  enabled: boolean;
  path: string;
  input_rate: number;
  output_rate: number;
  max_seconds: number;
}

export const fetchVoiceStatus = () => apiFetch<VoiceStatus>('/voice/');
