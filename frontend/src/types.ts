export type JobStatusValue =
  | 'pending'
  | 'parsing'
  | 'matching'
  | 'comparing'
  | 'generating'
  | 'needs_review'
  | 'complete'
  | 'failed'

export interface SchemaFields {
  sku_col: string | null
  description_col: string | null
  unit_price_col: string | null
  qty_col: string | null
  currency: string | null
  price_includes_tax: boolean | null
  header_row: number | null
  data_start_row: number | null
}

export interface ReviewItem {
  supplier_id: string
  supplier_name: string
  file_path: string
  confidence: number
  flags: string[]
  schema: SchemaFields
}

export interface JobPollResponse {
  job_id: string
  status: JobStatusValue
  detail: string
  result?: {
    html_path: string
    excel_path: string
    comparison?: ComparisonData
  }
  review_items?: ReviewItem[]
}

export interface ScenarioCard {
  name: string
  description: string
  total_spend: number
  total_saving: number
  saving_pct: number
  supplier_id: string | null
}

export interface SKURow {
  canonical_sku: string
  description: string | null
  baseline_price: number | null
  qty: number | null
  prices: Record<string, number | null>
  saving_pcts: Record<string, number | null>
  saving_dollars: Record<string, number | null>
  lowest_supplier: string | null
  highest_supplier: string | null
}

export interface SupplierSummary {
  supplier_id: string
  supplier_name: string
  total_spend: number
  total_saving: number
  saving_pct: number
  skus_quoted: number
  skus_missing: number
}

export interface ComparisonData {
  job_id: string
  baseline_supplier_id: string
  suppliers: string[]
  supplier_names: Record<string, string>
  scenarios: ScenarioCard[]
  sku_rows: SKURow[]
  supplier_summaries: Record<string, SupplierSummary>
  currency: string
}

export interface SupplierConfig {
  supplier_id: string
  supplier_name: string
  file: File
}
