export type RunSummary = {
  run_id: string; created_at?: string; status: string; running: boolean;
  candidate_count: number; reject_count: number; idea_event_count: number;
  manifest: Record<string, unknown>; analysis?: { total_problems?: number; submission_ready_count?: number };
}
export type CandidateSummary = { id: string; title: string; kind: string; path?: string; weaknesses: string[]; coverage: string[]; tests: number; updated_at?: number }
export type ProviderResult = { label: string; failure_type?: string; success?: boolean; score?: number; reason?: string; failed_case_ids?: string[] }
export type ProblemEvidence = { problem: string; attack_score?: number; submission_ready?: boolean; strong_fail_count?: number; providers?: ProviderResult[] }

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!response.ok) throw new Error((await response.text()) || `HTTP ${response.status}`)
  return response.json()
}

export function formatTime(value?: string) {
  if (!value) return '--'
  const m = value.match(/(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})/)
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}` : value
}
