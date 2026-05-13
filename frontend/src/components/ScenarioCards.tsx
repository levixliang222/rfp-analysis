import type { ScenarioCard } from '../types'

function fmt(v: number, cur: string) {
  return `${cur} ${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function fmtPct(v: number) {
  return `${v <= 0 ? '' : '+'}${v.toFixed(1)}%`
}

interface Props {
  scenarios: ScenarioCard[]
  currency: string
}

export default function ScenarioCards({ scenarios, currency }: Props) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-8">
      {scenarios.map(card => (
        <div key={card.name} className="bg-white border border-slate-200 rounded-2xl p-6">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-1">{card.name}</p>
          <p className="text-xs text-slate-400 mb-4">{card.description}</p>
          <p className="text-3xl font-bold text-slate-800">{fmt(card.total_spend, currency)}</p>
          {card.total_saving > 0 ? (
            <p className="text-sm text-green-600 font-medium mt-1">
              Save {fmt(card.total_saving, currency)} ({fmtPct(-card.saving_pct)})
            </p>
          ) : (
            <p className="text-sm text-slate-400 mt-1">Current baseline</p>
          )}
        </div>
      ))}
    </div>
  )
}
