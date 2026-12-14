import * as Dialog from '@radix-ui/react-dialog'
import * as Popover from '@radix-ui/react-popover'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, ChevronRight, Download, Plus, X } from 'lucide-react'
import { useState } from 'react'
import { type Api, type Brief, type Evidence, save } from './api'

function date(value: string) {
  return new Date(value).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })
}

// Missing observations have no numeric value. Keep them distinct from a measured zero.
function money(value: number | null, currency: string) {
  if (value == null) return '—'
  if (!/^[A-Z]{3}$/.test(currency)) return `${currency} ${value}`
  return new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-US', {
    style: 'currency',
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(value)
}

export function Report({ path, api, restart }: { path: string; api: Api; restart: () => void }) {
  const { data: b, error } = useQuery({
    queryKey: ['brief', path],
    queryFn: ({ signal }) => api<Brief>(`${path}/brief`, { signal }),
    staleTime: Infinity,
  })
  const [evidence, inspect] = useState<Evidence>()
  const [failed, set] = useState('')
  if (error)
    return (
      <p className="center" role="alert">
        {error.message}
      </p>
    )
  if (!b)
    return (
      <p className="center" role="status">
        Opening report…
      </p>
    )
  const { demand: d, compensation: c, notes: n, outlook: o, recommendation: r } = b
  const greenhouse = b.source.startsWith('Greenhouse')
  const publicBoards = greenhouse || b.source.startsWith('Public Employer Boards')
  const sourceUrl = greenhouse
    ? 'https://developers.greenhouse.io/job-board.html'
    : publicBoards
      ? ''
      : 'https://www.adzuna.co.uk/'
  const sourceLabel = greenhouse
    ? 'Selected employer boards via Greenhouse'
    : publicBoards
      ? b.source
      : 'The Adzuna API'
  const amount = (x: number | null) => money(x, c.currency)
  const show = (id: string) => inspect(b.evidence.registry[id])
  const stats = [
    ['Relevant postings', d.relevant, 'demand'],
    ['Median annual midpoint', amount(c.median), 'median'],
    ['Structured pay disclosed', c.disclosure_pct === null ? '—' : `${c.disclosure_pct}%`, 'disclosure'],
    ['Hiring employers', d.employer_count, 'employers'],
  ] as const
  return (
    <article className="report">
      <div className="flex items-center flex-wrap gap-3 print:hidden">
        <button type="button" onClick={restart} className="quiet">
          <Plus />
          New analysis
        </button>
        <Popover.Root>
          <Popover.Trigger className="outline-btn ml-auto">
            <Download />
            Export
          </Popover.Trigger>
          <Popover.Portal>
            <Popover.Content align="end" className="popover menu" sideOffset={5}>
              <Popover.Close asChild>
                <button type="button" onClick={() => save(JSON.stringify(b, null, 2), 'json')}>
                  Download JSON
                </button>
              </Popover.Close>
              <Popover.Close asChild>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      save(await api<string>(`${path}/brief/markdown`), 'md')
                      set('')
                    } catch {
                      set('Download failed. Try again.')
                    }
                  }}
                >
                  Download Markdown
                </button>
              </Popover.Close>
              {/* Allow Radix Popover to unmount cleanly before triggering print layout. */}
              <Popover.Close onClick={() => setTimeout(() => window.print(), 200)}>
                Print report
              </Popover.Close>
            </Popover.Content>
          </Popover.Portal>
        </Popover.Root>
      </div>
      {failed && <p role="alert">{failed}</p>}
      <h1>
        {b.role} <span>in {b.location}</span>
      </h1>
      <p className="meta">
        {date(b.generated)} ·{' '}
        {sourceUrl ? (
          <a href={sourceUrl} target="_blank" rel="noreferrer">
            {sourceLabel}
          </a>
        ) : (
          <span>{sourceLabel}</span>
        )}
      </p>
      <p className="lede">{b.summary.sentences.join(' ')}</p>
      <div className="outlook">
        <strong>
          {o.label}
          {o.provisional ? ' · Provisional' : ''}
        </strong>{' '}
        {o.reason}
      </div>
      <p className="meta">
        {n.assumptions[0]} {publicBoards && n.assumptions[1]}
      </p>
      <div className="stats">
        {stats.map(([label, value, id]) => (
          <button type="button" onClick={() => show(id)} key={id}>
            {label}
            <strong>{value}</strong>
          </button>
        ))}
      </div>
      <section>
        <h2>Compensation</h2>
        <p>
          {c.eligible} comparable {c.eligible === 1 ? 'salary' : 'salaries'} · {c.currency} per year ·{' '}
          {c.disclosed} of {d.relevant} {d.relevant === 1 ? 'posting' : 'postings'} with usable pay
          fields
        </p>
        {c.p25 !== null && c.p75 !== null && c.median !== null ? (
          <div className="range">
            {/* A zero-width IQR has no scale. Keep the values and their citations. */}
            {c.p75 > c.p25 && (
              <div className="track">
                <i
                  style={{
                    left: `${(100 * (c.median - c.p25)) / (c.p75 - c.p25)}%`,
                    transform: 'translateX(-50%)',
                  }}
                />
              </div>
            )}
            <div className="grid grid-cols-3 gap-2">
              {(
                [
                  ['25th percentile', c.p25, 'p25'],
                  ['Median', c.median, 'median'],
                  ['75th percentile', c.p75, 'p75'],
                ] as const
              ).map(([label, value, id]) => (
                <button key={id} type="button" onClick={() => show(id)}>
                  {label}
                  <strong>{amount(value)}</strong>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <p>No comparable salaries were disclosed in this currency.</p>
        )}
      </section>
      <section>
        <h2>Most requested skills</h2>
        <p>Share of matching postings that mention each skill.</p>
        {b.skills.map((v) => (
          <button className="bar" type="button" key={v.name} onClick={() => show(v.evidence_id)}>
            <span>{v.name}</span>
            <span>
              <i style={{ width: `${v.percent}%` }} />
            </span>
            <span>
              {v.count} · {v.percent}%
            </span>
            <ChevronRight />
          </button>
        ))}
        {!b.skills.length && <p>No explicit skills were identified.</p>}
      </section>
      <section>
        <h2>Top hiring employers</h2>
        {d.employers.map((v) => (
          <button type="button" className="row" key={v.name} onClick={() => show(v.evidence_id)}>
            {v.name}
            <span className="ml-auto">
              {v.count} {v.count === 1 ? 'ad' : 'ads'}
            </span>
            <ChevronRight />
          </button>
        ))}
        {!d.employers.length && <p>No employers were identified.</p>}
      </section>
      <section>
        <h2>Findings</h2>
        {b.insights.map((x) => (
          <button
            key={x.evidence_id}
            type="button"
            onClick={() => show(x.evidence_id)}
            className="row finding"
          >
            <span>
              {x.text}
              <small>
                {x.confidence} confidence · {x.support} supporting{' '}
                {x.support === 1 ? 'posting' : 'postings'}
              </small>
            </span>
            <ChevronRight className="ml-auto" />
          </button>
        ))}
      </section>
      <section>
        <h2>Recommended job ad</h2>
        <h3>{r.title}</h3>
        <p>
          {r.band
            ? `Annual range: ${amount(r.band[0])} to ${amount(r.band[1])}`
            : 'Insufficient evidence for a salary recommendation.'}
        </p>
        {!!r.skills.length && <p>Suggested skills: {r.skills.join(', ')}.</p>}
        <p>{r.action}</p>
      </section>
      {n.warnings.map((x) => (
        <p className="warning" key={x}>
          {x}
        </p>
      ))}
      <details>
        <summary>Run notes and search history</summary>
        <h3>{n.request}</h3>
        {n.exchanges.map((e, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: historical answers never reorder and can repeat
          <p key={`${e.question}-${i}`}>
            {e.question} <strong>{e.answer}</strong>
          </p>
        ))}
        <p>
          {n.plan.titles.join(', ')} · {n.plan.location} · {n.plan.days} days · Target {n.plan.target}
        </p>
        <p>
          {n.raw} retrieved, {n.invalid} invalid, {n.duplicates} duplicates, {n.analysed} analysed,{' '}
          {n.irrelevant} irrelevant, {n.unanalysed} unanalysed.
        </p>
        {n.attempts.map((a) => (
          <p key={`${a.query.title}-${a.query.days}-${a.query.radius}`}>
            <strong>{a.change}</strong> · {a.query.title}, {a.query.days} days,{' '}
            {a.query.radius ? `${a.query.radius} km` : 'place labels'} · {a.retrieved} retrieved ·{' '}
            {a.relevant_total} relevant so far.
          </p>
        ))}
        {n.assumptions.map((x) => (
          <p key={x}>{x}</p>
        ))}
      </details>
      <Dialog.Root
        open={!!evidence}
        onOpenChange={(open) => {
          if (!open) inspect(undefined)
        }}
      >
        {evidence && <Sources fact={evidence} b={b} />}
      </Dialog.Root>
    </article>
  )
}

function Sources({ fact, b }: { fact: Evidence; b: Brief }) {
  const ids = new Set(fact.posting_ids)
  const postings = b.evidence.postings.filter((p) => ids.has(p.id))
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="veil" />
      <Dialog.Content className="drawer">
        <div className="flex justify-between items-start">
          <Dialog.Title>{fact.metric}</Dialog.Title>
          <Dialog.Close className="icon" aria-label="Close evidence">
            <X />
          </Dialog.Close>
        </div>
        <Dialog.Description>{fact.method}</Dialog.Description>
        <h3>
          {fact.sample_size} supporting {fact.sample_size === 1 ? 'posting' : 'postings'} ·{' '}
          {fact.denominator} reviewed
        </h3>
        {!postings.length && <p>No postings in the retrieved sample matched this metric.</p>}
        {postings.map((p) => (
          <section key={p.id}>
            <strong>{p.title}</strong>
            <p>{[p.employer, p.location, p.created && date(p.created)].filter(Boolean).join(' · ')}</p>
            {fact.id.startsWith('skill-') && (
              <p>Extracted terms: {b.evidence.skill_mentions[p.id].join(', ')}</p>
            )}
            {(p.salary_min !== null || p.salary_max !== null) && (
              <p>
                {[...new Set([p.salary_min, p.salary_max])]
                  .filter((x) => x !== null)
                  .map((x) => money(x, p.currency))
                  .join(' – ')}{' '}
                · {p.period}
              </p>
            )}
            {p.url && /^https?:\/\//i.test(p.url) && (
              <a href={p.url} target="_blank" rel="noreferrer">
                View posting <ArrowUpRight />
              </a>
            )}
            <span className="attribution">
              {p.source} · {p.id}
            </span>
          </section>
        ))}
      </Dialog.Content>
    </Dialog.Portal>
  )
}
