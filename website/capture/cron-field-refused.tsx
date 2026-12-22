/**
 * Capture entry: the new-job form in German after the gateway refused the name.
 * Mounts the REAL JobForm; `POST /api/crons` answers the gateway's own 400 and
 * the form is submitted once on mount. ?theme=dark|light, ?lang=de|en|...
 */
import { useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Provider } from 'react-redux'
import { MemoryRouter } from 'react-router-dom'

import JobForm from '../src/components/JobForm'
import { initI18n } from '../src/i18n/all'
import { store } from '../src/store'
import '../src/index.css'

const params = new URLSearchParams(location.search)
document.documentElement.setAttribute('data-theme', params.get('theme') === 'light' ? 'kiro-light' : 'kiro-dark')

const REFUSAL = { error: 'name: exceeds max length 500', code: 'invalid_name' }

window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
  const refused = url.includes('/api/crons') && init?.method === 'POST'
  const body = refused ? REFUSAL : url.includes('/api/chat/folders') ? [] : {}
  return new Response(JSON.stringify(body), { status: refused ? 400 : 200, headers: { 'content-type': 'application/json' } })
}) as typeof window.fetch

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
const PREFILL = { name: 'Standup '.repeat(70).trim(), message: 'Summarize what the team shipped.', schedMode: 'weekly', weekDays: [1] } as never

function Harness() {
  const submit = useRef<(() => void) | null>(null)
  useEffect(() => { submit.current?.() }, [])
  return (
    <div className="min-h-screen bg-bg text-text p-6" data-capture-root>
      <div className="max-w-[560px] rounded-xl border border-border bg-bg-elevated p-4">
        <JobForm layout="vertical" agents={[]} defaultAgent="" prefill={PREFILL} submitRef={submit} onSaved={() => {}} />
      </div>
    </div>
  )
}

initI18n(params.get('lang') || 'de')
createRoot(document.getElementById('root')!).render(
  <Provider store={store}>
    <QueryClientProvider client={queryClient}><MemoryRouter><Harness /></MemoryRouter></QueryClientProvider>
  </Provider>,
)
