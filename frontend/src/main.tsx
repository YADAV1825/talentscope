import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, StrictMode, Suspense, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ApiError, authMode, client } from './api'
import { Workspace } from './Workspace'
import '@fontsource-variable/geist'
import '@fontsource-variable/newsreader'
import './style.css'

// Only guest-only builds skip Clerk. In "both" mode Clerk must resolve the
// current identity before any history or run request can be made.
const Authenticated = lazy(() => import('./session'))
export function Session({
  getToken,
  profile,
  ignoreHash,
}: {
  getToken?: () => Promise<string | null>
  profile?: React.ReactNode
  ignoreHash?: boolean
}) {
  // A new instance per identity prevents signed-out reports from flashing on account changes.
  const [cache] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // Never retry permanent 4xx errors such as 404 Analysis not found or 410 Expired.
            retry: (count, error) =>
              !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 1,
            refetchOnWindowFocus: false,
          },
        },
      }),
  )
  return (
    <QueryClientProvider client={cache}>
      <Workspace api={client(getToken)} profile={profile} ignoreHash={ignoreHash} />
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
