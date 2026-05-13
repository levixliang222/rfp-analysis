import type { ComparisonData, JobPollResponse } from './types'

const BASE = '/api'

export async function createJob(
  suppliers: { supplier_id: string; supplier_name: string; file: File }[],
  baselineSupplierId: string,
  userId: string
): Promise<{ job_id: string }> {
  const form = new FormData()
  const configs = suppliers.map(s => ({ supplier_id: s.supplier_id, supplier_name: s.supplier_name }))
  form.append('supplier_configs', JSON.stringify(configs))
  form.append('baseline_supplier_id', baselineSupplierId)
  form.append('user_id', userId)
  suppliers.forEach(s => form.append('files', s.file))

  const res = await fetch(`${BASE}/jobs`, { method: 'POST', body: form })
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function pollJob(jobId: string): Promise<JobPollResponse> {
  const res = await fetch(`${BASE}/jobs/${jobId}`)
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export async function submitReview(
  jobId: string,
  confirmedSchemas: { supplier_id: string; currency: string; schema: object }[]
): Promise<void> {
  const res = await fetch(`${BASE}/jobs/${jobId}/review`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmed_schemas: confirmedSchemas }),
  })
  if (!res.ok) throw new Error(await res.text())
}

export async function getComparison(jobId: string): Promise<ComparisonData> {
  const res = await fetch(`${BASE}/jobs/${jobId}/comparison`)
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export function excelDownloadUrl(jobId: string): string {
  return `${BASE}/jobs/${jobId}/excel`
}
