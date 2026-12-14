import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, StrictMode, Suspense, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { authMode, client } from './api'
import { Workspace } from './Workspace'
import '@fontsource-variable/geist'
import '@fontsource-variable/newsreader'
import './style.css'

// Guest evaluation doesn't need to load a third-party identity script.
const Authenticated = lazy(() => import('./session'))
export function Session({
  getToken,
  profile,
}: {
  getToken?: () => Promise<string | null>
  profile?: React.ReactNode
}) {
  // A new instance per identity prevents signed-out reports from flashing on account changes.
  const [cache] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } }),
  )
  return (
    <QueryClientProvider client={cache}>
      <Workspace api={client(getToken)} profile={profile} />
    </QueryClientProvider>
  )
}
const root = document.getElementById('root')
if (!root) throw Error('Missing root')
document.documentElement.dataset.theme =
  localStorage.getItem('ts.theme') ??
  (matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light')
createRoot(root).render(
  <StrictMode>
    <Suspense
      fallback={
        <p className="center" role="status">
          Opening workspace…
        </p>
      }
    >
      {authMode === 'guest' ? <Session /> : <Authenticated />}
    </Suspense>
  </StrictMode>,
)
