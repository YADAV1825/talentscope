import * as Dialog from '@radix-ui/react-dialog'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  Check,
  ChevronRight,
  Clock3,
  FileText,
  LoaderCircle,
  Menu,
  Moon,
  PanelLeft,
  Plus,
  Search,
  Sun,
  UserRound,
  X,
} from 'lucide-react'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import type { Api, Pause, Run } from './api'
import { Intake } from './Intake'
import { Report } from './Report'

function Sheet({
  children,
  title,
  trigger,
  side = false,
}: {
  children: ReactNode
  title: string
  trigger: ReactNode
  side?: boolean
}) {
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="veil" />
        <Dialog.Content aria-describedby={undefined} className={side ? 'drawer nav-drawer' : 'modal'}>
          <div className="flex justify-between items-center">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close className="icon" aria-label="Close">
              <X />
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function History({ items, select }: { items: Run[]; select: (id: string) => void }) {
  const [term, set] = useState('')
  const matching = items.filter((r) => r.request.toLowerCase().includes(term.toLowerCase()))
  return (
    <>
      <input
        type="search"
        aria-label="Search analyses"
        placeholder="Search by role or location"
        value={term}
        onChange={(e) => set(e.target.value)}
      />
      {matching.map((r) => (
        <Dialog.Close className="history-item" key={r.id} onClick={() => select(r.id)}>
          {r.request}
          <small>{new Date(r.created).toLocaleDateString()}</small>
        </Dialog.Close>
      ))}
      {!matching.length && (
        <p>{items.length ? 'No matches found.' : 'Your analyses will appear here.'}</p>
      )}
    </>
  )
}

export function Workspace({
  api,
  profile,
  ignoreHash = false,
}: {
  api: Api
  profile?: ReactNode
  ignoreHash?: boolean
}) {
  const [id, choose] = useState(() => (ignoreHash ? '' : location.hash.slice(1)))
  const [collapsed, collapse] = useState(false)
  const [dark, theme] = useState(document.documentElement.dataset.theme === 'dark')
  const [mobile, open] = useState(false)
  const [reset, clear] = useState(0)
  const cache = useQueryClient()
  const history = useQuery({
    queryKey: ['history'],
    queryFn: ({ signal }) => api<Run[]>('/history', { signal }),
  })
  const items = history.data ?? []
  const generation = useRef('')
  // Keep the navigation callback independent of the lifetime of an old mutation.
  useEffect(() => {
    generation.current = `${id}:${reset}`
    // A late start response from a signed-out account must not rewrite the new session's URL.
    return () => {
      generation.current = ''
    }
  }, [id, reset])
  const create = useMutation({
    mutationFn: (body: object) => api<Run>('/runs', { body }),
    onMutate: () => generation.current,
    onSuccess: (r, _, token) => {
      cache.invalidateQueries({ queryKey: ['history'] })
      if (token === generation.current) select(r.id)
    },
  })
  const resetCreateRef = useRef(create.reset)
  resetCreateRef.current = create.reset
  function select(next: string) {
    choose(next)
    open(false)
    if (!next) {
      clear((x) => x + 1)
      resetCreateRef.current()
    }
    if (location.hash.slice(1) !== next) location.hash = next
    window.scrollTo(0, 0)
  }
  const selectRef = useRef(select)
  selectRef.current = select
  useEffect(() => {
    function hash() {
      choose(location.hash.slice(1))
      open(false)
      window.scrollTo(0, 0)
    }
    function shortcut(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'o') {
        e.preventDefault()
        selectRef.current('')
      }
    }
    window.addEventListener('hashchange', hash)
    window.addEventListener('keydown', shortcut)
    return () => {
      window.removeEventListener('hashchange', hash)
      window.removeEventListener('keydown', shortcut)
    }
  }, [])
  const sidebar = (
    <>
      <div className="brand">
        <img src="/mark.svg" alt="" />
        TalentScope
        <button
          className="icon ml-auto desktop"
          type="button"
          aria-label="Collapse navigation"
          onClick={() => collapse(true)}
        >
          <PanelLeft />
        </button>
      </div>
      <button className="new" type="button" onClick={() => select('')}>
        <Plus />
        New analysis
        <kbd className="ml-auto desktop">
          {navigator.platform.includes('Mac') ? '⇧ ⌘ O' : 'Ctrl ⇧ O'}
        </kbd>
      </button>
      <Sheet
        title="Search analyses"
        trigger={
          <button type="button" className="nav-link">
            <Search />
            Search analyses
          </button>
        }
      >
        <History items={items} select={select} />
      </Sheet>
      <h2 className="recent">Recent analyses</h2>
      <nav aria-label="Recent analyses">
        {items.map((r) => (
          <button
            type="button"
            key={r.id}
            className="nav-link"
            aria-current={r.id === id ? 'page' : undefined}
            onClick={() => select(r.id)}
          >
            {r.status === 'failed' ? (
              <AlertCircle />
            ) : r.status === 'completed' ? (
              <FileText />
            ) : (
              <Clock3 />
            )}
            <span className="truncate">{r.request}</span>
          </button>
        ))}
        {!items.length && (
          <p>
            {history.isError
              ? 'History unavailable.'
              : history.isPending
                ? 'Loading…'
                : 'No analyses yet'}
          </p>
        )}
      </nav>
      <div className="profile">
        {profile ?? (
          <>
            <span className="avatar">
              <UserRound />
            </span>
            <span>
              Guest workspace<small>On this browser</small>
            </span>
          </>
        )}
      </div>
    </>
  )
  return (
    <div className={`shell ${collapsed ? 'collapsed' : ''}`}>
      {!collapsed && <aside className="sidebar desktop">{sidebar}</aside>}
      <main>
        <header className="toolbar">
          {collapsed && (
            <button
              type="button"
              aria-label="Open navigation"
              className="desktop icon"
              onClick={() => collapse(false)}
            >
              <PanelLeft />
            </button>
          )}
          <Dialog.Root open={mobile} onOpenChange={open}>
            <Dialog.Trigger aria-label="Open navigation" className="mobile icon">
              <Menu />
            </Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className="veil" />
              <Dialog.Content aria-describedby={undefined} className="sidebar mobile-nav">
                <Dialog.Title className="sr-only">Navigation</Dialog.Title>
                <Dialog.Close aria-label="Close navigation" className="icon close-nav">
                  <X />
                </Dialog.Close>
                {sidebar}
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
          <span className="mobile mobile-brand">TalentScope</span>
          <div className="ml-auto flex items-center gap-3">
            <Sheet
              title="How it works"
              trigger={
                <button className="quiet" type="button">
                  <BookOpen />
                  How it works
                </button>
              }
            >
              <h3>Describe the hire</h3>
              <p>
                Enter a specific role and location. Add seniority, currency, or work arrangement if they
                matter.
              </p>
              <h3>Set the scope</h3>
              <p>
                Answer any follow-up questions. Turn on Review plan before you start to edit titles,
                location, date window, and sample target.
              </p>
              <h3>Check the evidence</h3>
              <p>
                Open a finding to inspect the ads behind it. Coverage depends on which employers publish
                to the boards we search. A small sample can miss jobs in your area.
              </p>
            </Sheet>
            <button
              type="button"
              className="icon"
              aria-label={dark ? 'Light theme' : 'Dark theme'}
              onClick={() => {
                const value = dark ? 'light' : 'dark'
                localStorage.setItem('ts.theme', value)
                document.documentElement.dataset.theme = value
                theme(!dark)
              }}
            >
              {dark ? <Sun /> : <Moon />}
            </button>
          </div>
        </header>
        {id ? (
          <Active key={id} id={id} api={api} restart={() => select('')} />
        ) : (
          <Intake
            key={reset}
            busy={create.isPending}
            error={create.error?.message ?? ''}
            submit={create.mutate}
          />
        )}
        {!id && <footer>Based on a sample of public job postings</footer>}
      </main>
    </div>
  )
}

function Active({ id, api, restart }: { id: string; api: Api; restart: () => void }) {
  const path = `/runs/${encodeURIComponent(id)}`
  const cache = useQueryClient()
  // Query keys isolate runs; passing the signal cancels a stale poll when navigating.
  const run = useQuery({
    queryKey: ['run', id],
    queryFn: ({ signal }) => api<Run>(path, { signal }),
    refetchInterval: (q) => (['running', 'created'].includes(q.state.data?.status ?? '') ? 1200 : false),
  })
  const r = run.data
  const resume = useMutation({
    // A refetch begun before submission could otherwise restore the old form after a 202.
    onMutate: () => cache.cancelQueries({ queryKey: ['run', id] }),
    mutationFn: (body: object) => api<Run>(`${path}/resume`, { body }),
    onSuccess: (next) => cache.setQueryData(['run', id], next),
    // Recover authoritative pause state if a concurrent tab or double-click returns 409.
    onError: () => run.refetch(),
  })
  const pauseId = r?.pause?.pause_id
  const prevPauseId = useRef(pauseId)
  const resetResume = resume.reset
  useEffect(() => {
    // Clear stale resume errors when advancing past a pause while preserving active form validation errors.
    if (prevPauseId.current !== pauseId) {
      prevPauseId.current = pauseId
      resetResume()
    }
  }, [pauseId, resetResume])
  useEffect(() => {
    if (r?.status && r.status !== 'running') cache.invalidateQueries({ queryKey: ['history'] })
  }, [r?.status, cache])
  if (run.error || r?.error)
    return (
      <div className="step">
        <h1>Analysis interrupted</h1>
        <p role="alert">{r?.error || run.error?.message}</p>
        <div className="flex flex-wrap gap-3">
          {run.error && !r?.error && (
            <button type="button" onClick={() => run.refetch()} className="outline-btn">
              Retry
            </button>
          )}
          <button type="button" onClick={restart} className="primary">
            New analysis
          </button>
        </div>
      </div>
    )
  if (!r)
    return (
      <p className="center" role="status">
        Opening analysis…
      </p>
    )
  if (r.status === 'completed') return <Report path={path} api={api} restart={restart} />
  return (
    <div className="step">
      <p className="request">{r.request}</p>
      {r.pause ? (
        <FollowUp
          key={r.pause.pause_id}
          pause={r.pause}
          busy={resume.isPending}
          submit={resume.mutate}
        />
      ) : (
        <section aria-live="polite">
          <h1>Analysing your market</h1>
          {r.events.map((event, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: events are append-only and can repeat on expansion
            <div className="event" key={`${event.stage}-${i}`}>
              <Check />
              {event.stage}
              <strong className="ml-auto">{event.count}</strong>
            </div>
          ))}
          <div className="event active">
            <LoaderCircle />
            {r.events.length ? 'Analysis in progress…' : 'Understanding your request…'}
          </div>
        </section>
      )}
      {resume.error && <p role="alert">{resume.error.message}</p>}
    </div>
  )
}

function FollowUp({
  pause,
  submit,
  busy,
}: {
  pause: Pause
  submit: (data: object) => void
  busy: boolean
}) {
  const p = pause.plan
  const [error, set] = useState('')
  return (
    <form
      className="follow"
      onSubmit={(event) => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        const payload = { pause_id: pause.pause_id }
        if (!p) {
          submit({ ...payload, answers: form.getAll('answer') })
          return
        }
        // An ATS title can contain commas ("Engineer, Payments"). Preserve
        // the approved array even if the reviewer only changes the target.
        const titles = String(form.get('titles'))
          .split('\n')
          .map((x) => x.trim())
          .filter(Boolean)
        if (
          !titles.length ||
          titles.length > 4 ||
          titles.some((x) => x.length > 100) ||
          new Set(titles.map((x) => x.toLowerCase())).size !== titles.length
        ) {
          set('Enter one to four distinct titles, one per line, up to 100 characters each.')
          return
        }
        set('')
        submit({
          ...payload,
          plan: {
            titles,
            location: form.get('location'),
            days: Number(form.get('days')),
            target: Number(form.get('target')),
          },
        })
      }}
    >
      <h1>{p ? 'Review your search plan' : 'A few details first'}</h1>
      {p ? (
        <>
          <p>Edit the scope before searching in {pause.country?.toUpperCase()}.</p>
          <label>
            Job titles, one per line
            <textarea name="titles" rows={4} required defaultValue={p.titles.join('\n')} />
          </label>
          <label>
            Location
            <input name="location" maxLength={100} required defaultValue={p.location} />
          </label>
          <div className="grid grid-cols-2 gap-4">
            <label>
              Past days
              <input
                type="number"
                required
                min={1}
                max={pause.max_days}
                name="days"
                defaultValue={p.days}
              />
            </label>
            <label>
              Target postings
              <input type="number" required min={1} max={500} name="target" defaultValue={p.target} />
            </label>
          </div>
        </>
      ) : (
        pause.questions.map((q, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: order is fixed by this pause ID
          <label key={`${i}-${q}`}>
            {q}
            <input required name="answer" maxLength={300} placeholder="Your answer" />
          </label>
        ))
      )}
      {error && <p role="alert">{error}</p>}
      <button className="primary" disabled={busy} type="submit">
        {p ? 'Approve and search' : 'Continue'}
        {p ? <ArrowRight /> : <ChevronRight />}
      </button>
    </form>
  )
}
