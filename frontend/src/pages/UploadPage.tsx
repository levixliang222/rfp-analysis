import { useRef, useState } from 'react'
import type { SupplierConfig } from '../types'
import { createJob } from '../api'

interface Props {
  onJobCreated: (jobId: string) => void
}

export default function UploadPage({ onJobCreated }: Props) {
  const [suppliers, setSuppliers] = useState<SupplierConfig[]>([])
  const [baselineId, setBaselineId] = useState<string>('')
  const [userId, setUserId] = useState('user1')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  function handleFiles(fileList: FileList | null) {
    if (!fileList) return
    const newEntries: SupplierConfig[] = Array.from(fileList).map((f, i) => ({
      supplier_id: `sup_${Date.now()}_${i}`,
      supplier_name: f.name.replace(/\.xlsx?$/i, ''),
      file: f,
    }))
    setSuppliers(prev => {
      const updated = [...prev, ...newEntries]
      if (!baselineId && updated.length > 0) setBaselineId(updated[0].supplier_id)
      return updated
    })
  }

  function updateName(id: string, name: string) {
    setSuppliers(prev => prev.map(s => s.supplier_id === id ? { ...s, supplier_name: name } : s))
  }

  function remove(id: string) {
    setSuppliers(prev => {
      const next = prev.filter(s => s.supplier_id !== id)
      if (baselineId === id) setBaselineId(next[0]?.supplier_id ?? '')
      return next
    })
  }

  async function handleSubmit() {
    if (suppliers.length < 2) { setError('Upload at least 2 supplier files.'); return }
    if (!baselineId) { setError('Select a baseline supplier.'); return }
    setError(null)
    setSubmitting(true)
    try {
      const { job_id } = await createJob(suppliers, baselineId, userId)
      onJobCreated(job_id)
    } catch (e: any) {
      setError(e.message)
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
      <div className="bg-white rounded-2xl shadow-sm border border-slate-200 w-full max-w-2xl p-8">
        <h1 className="text-2xl font-bold text-slate-800 mb-1">Quote Comparison</h1>
        <p className="text-slate-500 text-sm mb-8">Upload supplier Excel files to start the analysis.</p>

        {/* User ID */}
        <label className="block text-xs font-semibold text-slate-500 uppercase tracking-wide mb-1">
          Your ID
        </label>
        <input
          className="w-full border border-slate-200 rounded-lg px-3 py-2 text-sm mb-6 focus:outline-none focus:ring-2 focus:ring-blue-500"
          value={userId}
          onChange={e => setUserId(e.target.value)}
          placeholder="e.g. category_manager_1"
        />

        {/* Drop zone */}
        <div
          className="border-2 border-dashed border-slate-300 rounded-xl p-8 text-center cursor-pointer hover:border-blue-400 transition mb-6"
          onClick={() => fileRef.current?.click()}
          onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); handleFiles(e.dataTransfer.files) }}
        >
          <p className="text-slate-500 text-sm">Drop .xlsx files here or <span className="text-blue-600 font-medium">click to browse</span></p>
          <p className="text-slate-400 text-xs mt-1">One file per supplier</p>
          <input ref={fileRef} type="file" accept=".xlsx,.xls" multiple className="hidden"
            onChange={e => handleFiles(e.target.files)} />
        </div>

        {/* Supplier list */}
        {suppliers.length > 0 && (
          <div className="space-y-3 mb-6">
            <p className="text-xs font-semibold text-slate-500 uppercase tracking-wide">
              Suppliers — pick the baseline (current spend)
            </p>
            {suppliers.map(s => (
              <div key={s.supplier_id} className="flex items-center gap-3 p-3 bg-slate-50 rounded-lg">
                <input
                  type="radio"
                  name="baseline"
                  checked={baselineId === s.supplier_id}
                  onChange={() => setBaselineId(s.supplier_id)}
                  className="accent-blue-600"
                />
                <div className="flex-1 min-w-0">
                  <input
                    className="w-full bg-transparent border-b border-slate-200 text-sm text-slate-700 focus:outline-none focus:border-blue-400 pb-0.5"
                    value={s.supplier_name}
                    onChange={e => updateName(s.supplier_id, e.target.value)}
                    placeholder="Supplier name"
                  />
                  <p className="text-xs text-slate-400 truncate mt-0.5">{s.file.name}</p>
                </div>
                {baselineId === s.supplier_id && (
                  <span className="text-xs bg-blue-100 text-blue-700 px-2 py-0.5 rounded-full font-medium shrink-0">Baseline</span>
                )}
                <button onClick={() => remove(s.supplier_id)}
                  className="text-slate-400 hover:text-red-500 text-lg leading-none shrink-0">×</button>
              </div>
            ))}
          </div>
        )}

        {error && <p className="text-red-500 text-sm mb-4">{error}</p>}

        <button
          onClick={handleSubmit}
          disabled={submitting || suppliers.length < 2}
          className="w-full bg-blue-900 text-white rounded-xl py-3 font-semibold text-sm hover:bg-blue-800 disabled:opacity-40 disabled:cursor-not-allowed transition"
        >
          {submitting ? 'Submitting…' : 'Run Comparison'}
        </button>
      </div>
    </div>
  )
}
