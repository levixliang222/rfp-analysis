import { useState } from 'react'
import type { ReviewItem } from './types'
import UploadPage from './pages/UploadPage'
import ProcessingPage from './pages/ProcessingPage'
import ReviewPage from './pages/ReviewPage'
import DashboardPage from './pages/DashboardPage'

type Page = 'upload' | 'processing' | 'review' | 'dashboard'

export default function App() {
  const [page, setPage] = useState<Page>('upload')
  const [jobId, setJobId] = useState<string>('')
  const [reviewItems, setReviewItems] = useState<ReviewItem[]>([])
  const [failedMsg, setFailedMsg] = useState<string | null>(null)

  function reset() {
    setPage('upload')
    setJobId('')
    setReviewItems([])
    setFailedMsg(null)
  }

  if (page === 'upload') return (
    <UploadPage onJobCreated={id => { setJobId(id); setPage('processing') }} />
  )

  if (page === 'processing') return (
    <ProcessingPage
      jobId={jobId}
      onComplete={() => setPage('dashboard')}
      onReview={items => { setReviewItems(items); setPage('review') }}
      onFailed={msg => { setFailedMsg(msg); setPage('upload') }}
    />
  )

  if (page === 'review') return (
    <ReviewPage
      jobId={jobId}
      items={reviewItems}
      onSubmitted={() => setPage('processing')}
    />
  )

  return <DashboardPage jobId={jobId} onReset={reset} />
}
