import { useState } from 'react'
import { submitReview } from '../api'
import type { ReviewItem, SchemaFields } from '../types'

interface Props {
  jobId: string
  items: ReviewItem[]
  onSubmitted: () => void
}

const COL_FIELDS: { key: keyof SchemaFields; label: string; type: 'text' | 'number' | 'checkbox' }[] = [
  { key: 'sku_col', label: 'SKU column', type: 'text' },
  { key: 'description_col', label: 'Description column', type: 'text' },
  { key: 'unit_price_col', label: 'Unit price column', type: 'text' },
  { key: 'qty_col', label: 'Qty column', type: 'text' },
  { key: 'currency', label: 'Currency (ISO 4217)', type: 'text' },
  { key: 'header_row', label: 'Header row #', type: 'number' },
  { key: 'data_start_row', label: 'Data start row #', type: 'number' },
  { key: 'price_includes_tax', label: 'Price includes tax?', type: 'checkbox' },
]

export default function ReviewPage({ jobId, items, onSubmitted }: Props) {
  const [schemas, setSchemas] = useState<Record<string, SchemaFields>>(
    Object.fromEntries(items.map(it => [it.supplier_id, { ...it.schema }]))
  )
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function update(supId: string, field: keyof SchemaFields, value: unknown) {
    setSchemas(prev => ({ ...prev, [supId]: { ...prev[supId], [field]: value } }))
  }

  async function handleSubmit() {
    setSubmitting(true)
    setError(null)
    try {
      const confirmed = items.map(it => ({
        supplier_id: it.supplier_id,
        currency: schemas[it.supplier_id].currency ?? 'USD',
        schema: schemas[it.supplier_id],
      }))
      await submitReview(jobId, confirmed)
      onSubmitted()
    } catch (e: any) {
      setError(e.message)
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 p-6">
      <div className="max-w-3xl mx-auto">
        <h1 className="text-2xl font-bold text-slate-800 mb-1">Schema Review Required</h1>
        <p className="text-slate-500 text-sm mb-8">
          The following files had low confidence schema detection. Please confirm or correct the column mapping.
        </p>

        <div className="space-y-6">
          {items.map(item => (
            <div key={item.supplier_id} className="bg-white border border-slate-200 rounded-2xl p-6">
              <div className="flex items-start justify-between mb-4">
                <div>
                  <h2 className="font-semibold text-slate-800">{item.supplier_name}</h2>
                  <p className="text-xs text-slate-400">{item.file_path.split(/[/\\]/).pop()}</p>
                </div>
                <span className="text-xs bg-amber-100 text-amber-700 px-2 py-1 rounded-full font-medium">
                  Confidence: {(item.confidence * 100).toFixed(0)}%
                </span>
              </div>

              {item.flags.length > 0 && (
                <div className="bg-amber-50 rounded-lg p-3 mb-4">
                  {item.flags.map((f, i) => (
                    <p key={i} className="text-xs text-amber-700">⚠ {f}</p>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
                {COL_FIELDS.map(({ key, label, type }) => {
                  const val = schemas[item.supplier_id][key]
                  return (
                    <div key={key}>
                      <label className="block text-xs text-slate-500 mb-1">{label}</label>
                      {type === 'checkbox' ? (
                        <input
                          type="checkbox"
                          checked={val === true}
                          onChange={e => update(item.supplier_id, key, e.target.checked)}
                          className="accent-blue-600 w-4 h-4"
                        />
                      ) : (
                        <input
                          type={type}
                          value={val === null || val === undefined ? '' : String(val)}
                          onChange={e => update(item.supplier_id, key,
                            type === 'number' ? (e.target.value ? Number(e.target.value) : null) : e.target.value || null
                          )}
                          className="w-full border border-slate-200 rounded-lg px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                          placeholder={type === 'text' ? 'e.g. A' : ''}
                        />
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
        </div>

        {error && <p className="text-red-500 text-sm mt-4">{error}</p>}

        <button
          onClick={handleSubmit}
          disabled={submitting}
          className="mt-6 w-full bg-blue-900 text-white rounded-xl py-3 font-semibold text-sm hover:bg-blue-800 disabled:opacity-40 transition"
        >
          {submitting ? 'Resuming pipeline…' : 'Confirm & Continue'}
        </button>
      </div>
    </div>
  )
}
