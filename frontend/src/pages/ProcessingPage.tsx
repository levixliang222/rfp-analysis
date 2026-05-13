import { useEffect, useState } from 'react'
import { pollJob } from '../api'
import type { JobPollResponse, ReviewItem } from '../types'

const STATUS_LABELS: Record<string, string> = {
  pending: 'Queued…',
  parsing: 'Reading Excel files…',
  matching: 'Matching SKUs across suppliers…',
  comparing: 'Calculating savings…',
  generating: 'Generating reports…',
  needs_review: 'Schema review needed',
  complete: 'Done!',
  failed: 'Failed',
}

const STEPS = ['parsing', 'matching', 'comparing', 'generating', 'complete']

interface Props {
  jobId: string
  onComplete: () => void
  onReview: (items: ReviewItem[]) => void
  onFailed: (detail: string) => void
}

export default function ProcessingPage({ jobId, onComplete, onReview, onFailed }: Props) {
  const [poll, setPoll] = useState<JobPollResponse | null>(null)

  useEffect(() => {
    let cancelled = false
    async function tick() {
      try {
        const data = await pollJob(jobId)
        if (!cancelled) {
          setPoll(data)
          if (data.status === 'complete') { onComplete(); return }
          if (data.status === 'needs_review') { onReview(data.review_items ?? []); return }
          if (data.status === 'failed') { onFailed(data.detail); return }
          setTimeout(tick, 2000)
        }
      } catch {
        if (!cancelled) setTimeout(tick, 3000)
      }
    }
    tick()
    return () => { cancelled = true }
  }, [jobId])

  const currentStep = STEPS.indexOf(poll?.status ?? 'pending')

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
      <div className="bg-white rounded-2xl shadow-sm border border-slate-200 w-full max-w-md p-10 text-center">
        <div className="w-14 h-14 rounded-full bg-blue-100 flex items-center justify-center mx-auto mb-6">
          <span className="text-2xl animate-spin inline-block">⚙</span>
        </div>
        <h2 className="text-xl font-bold text-slate-800 mb-2">
          {STATUS_LABELS[poll?.status ?? 'pending']}
        </h2>
        <p className="text-slate-400 text-sm mb-8">Job ID: {jobId}</p>

        {/* Progress steps */}
        <div className="flex items-center justify-between text-xs text-slate-400 mb-2 px-2">
          {STEPS.filter(s => s !== 'complete').map((step, i) => (
            <div key={step} className={`flex flex-col items-center gap-1 ${i <= currentStep - 1 ? 'text-blue-600' : ''}`}>
              <div className={`w-3 h-3 rounded-full border-2 ${i <= currentStep - 1 ? 'bg-blue-600 border-blue-600' : 'border-slate-300'}`} />
              <span className="capitalize hidden sm:block">{step}</span>
            </div>
          ))}
        </div>

        {poll?.detail && (
          <p className="text-slate-500 text-xs mt-4">{poll.detail}</p>
        )}
      </div>
    </div>
  )
}
