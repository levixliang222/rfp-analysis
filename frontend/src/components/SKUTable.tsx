import type { ComparisonData, SKURow, SupplierSummary } from '../types'

function fmtMoney(v: number | null, cur: string) {
  if (v === null || v === undefined) return '—'
  return `${cur} ${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function fmtPct(v: number | null) {
  if (v === null || v === undefined) return '—'
  const sign = v > 0 ? '+' : ''
  return `${sign}${v.toFixed(1)}%`
}

function cellClass(row: SKURow, supId: string): string {
  const price = row.prices[supId]
  if (price === null || price === undefined) return 'bg-gray-50 text-gray-400'
  if (row.lowest_supplier === row.highest_supplier) return 'bg-green-50 text-green-700 font-semibold'
  if (supId === row.lowest_supplier) return 'bg-green-50 text-green-700 font-semibold'
  if (supId === row.highest_supplier) return 'bg-red-50 text-red-700 font-semibold'
  return 'bg-yellow-50 text-yellow-700 font-semibold'
}

interface Props {
  data: ComparisonData
}

export default function SKUTable({ data }: Props) {
  const { suppliers, supplier_names, supplier_summaries, sku_rows, currency, baseline_supplier_id } = data
  const baseName = supplier_names[baseline_supplier_id] ?? baseline_supplier_id

  return (
    <div className="overflow-x-auto bg-white border border-slate-200 rounded-2xl">
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="bg-slate-800 text-white">
            <th className="text-left px-4 py-3 font-semibold rounded-tl-2xl">SKU</th>
            <th className="text-left px-4 py-3 font-semibold">Description</th>
            <th className="text-right px-4 py-3 font-semibold">Baseline ({baseName})</th>
            <th className="text-right px-4 py-3 font-semibold">Qty</th>
            {suppliers.map((s, i) => (
              <th key={s} className={`text-right px-4 py-3 font-semibold ${i === suppliers.length - 1 ? 'rounded-tr-2xl' : ''}`}>
                {supplier_names[s] ?? s}
              </th>
            ))}
          </tr>
        </thead>

        <tbody>
          {sku_rows.map((row, ri) => (
            <tr key={row.canonical_sku} className={ri % 2 === 0 ? 'bg-white' : 'bg-slate-50'}>
              <td className="px-4 py-2.5 font-mono font-semibold text-slate-700">{row.canonical_sku}</td>
              <td className="px-4 py-2.5 text-slate-500">{row.description ?? '—'}</td>
              <td className="px-4 py-2.5 text-right text-slate-600">{fmtMoney(row.baseline_price, currency)}</td>
              <td className="px-4 py-2.5 text-right text-slate-400">{row.qty ?? '—'}</td>
              {suppliers.map(s => {
                const price = row.prices[s]
                const pct = row.saving_pcts[s]
                return (
                  <td key={s} className={`px-4 py-2.5 text-right ${cellClass(row, s)}`}>
                    {price === null || price === undefined
                      ? <span className="text-gray-400">No quote</span>
                      : <>
                          {fmtMoney(price, currency)}
                          <span className="block text-xs opacity-75">{fmtPct(pct)}</span>
                        </>
                    }
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>

        <tfoot>
          <tr className="bg-slate-800 text-white font-bold">
            <td className="px-4 py-3 rounded-bl-2xl" colSpan={2}>Total</td>
            <td className="px-4 py-3 text-right">{fmtMoney(data.scenarios[0]?.total_spend ?? null, currency)}</td>
            <td className="px-4 py-3 text-right text-slate-400">—</td>
            {suppliers.map((s, i) => {
              const summ: SupplierSummary | undefined = supplier_summaries[s]
              return (
                <td key={s} className={`px-4 py-3 text-right ${i === suppliers.length - 1 ? 'rounded-br-2xl' : ''}`}>
                  {summ ? (
                    <>
                      {fmtMoney(summ.total_spend, currency)}
                      <span className="block text-xs text-blue-200">
                        Save {fmtMoney(summ.total_saving, currency)} ({fmtPct(-summ.saving_pct)})
                      </span>
                    </>
                  ) : '—'}
                </td>
              )
            })}
          </tr>
        </tfoot>
      </table>
    </div>
  )
}
