import { useEffect, useState } from 'react'
import { getComparison, excelDownloadUrl } from '../api'
import type { ComparisonData } from '../types'
import ScenarioCards from '../components/ScenarioCards'
import SKUTable from '../components/SKUTable'

interface Props {
  jobId: string
  onReset: () => void
}

export default function DashboardPage({ jobId, onReset }: Props) {
  const [data, setData] = useState<ComparisonData | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getComparison(jobId)
      .then(setData)
      .catch(e => setError(e.message))
  }, [jobId])

  if (error) return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
      <div className="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 text-center max-w-md">
        <p className="text-red-500 font-medium mb-4">{error}</p>
        <button onClick={onReset} className="text-blue-600 text-sm underline">Start over</button>
      </div>
    </div>
  )

  if (!data) return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center">
      <p className="text-slate-400">Loading results…</p>
    </div>
  )

  return (
    <div className="min-h-screen bg-slate-50">
      <div className="max-w-7xl mx-auto px-6 py-8">
        {/* Header */}
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-2xl font-bold text-slate-800">Quote Comparison</h1>
            <p className="text-slate-400 text-sm mt-1">
              Job {jobId} &mdash; Currency: {data.currency}
            </p>
          </div>
          <div className="flex gap-3">
            <a
              href={excelDownloadUrl(jobId)}
              download
              className="bg-slate-800 text-white text-sm font-semibold px-4 py-2 rounded-lg hover:bg-slate-700 transition"
            >
              Download Excel
            </a>
            <button
              onClick={onReset}
              className="border border-slate-200 text-slate-600 text-sm font-semibold px-4 py-2 rounded-lg hover:bg-slate-100 transition"
            >
              New Analysis
            </button>
          </div>
        </div>

        {/* Scenario cards */}
        <ScenarioCards scenarios={data.scenarios} currency={data.currency} />

        {/* Legend */}
        <div className="flex gap-4 text-xs text-slate-500 mb-3">
          <span className="flex items-center gap-1.5"><span className="w-3 h-3 rounded-sm bg-green-100 border border-green-300 inline-block" /> Lowest price</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-3 rounded-sm bg-yellow-100 border border-yellow-300 inline-block" /> Mid price</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-3 rounded-sm bg-red-100 border border-red-300 inline-block" /> Highest price</span>
          <span className="flex items-center gap-1.5"><span className="w-3 h-3 rounded-sm bg-gray-100 border border-gray-300 inline-block" /> No quote</span>
        </div>

        {/* SKU table */}
        <SKUTable data={data} />
      </div>
    </div>
  )
}
