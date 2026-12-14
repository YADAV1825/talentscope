import * as Popover from '@radix-ui/react-popover'
import * as Switch from '@radix-ui/react-switch'
import {
  ArrowUp,
  ArrowUpRight,
  ChartNoAxesColumn,
  CodeXml,
  PenTool,
  SlidersHorizontal,
} from 'lucide-react'
import { useRef, useState } from 'react'

// A static horizon built from two families of contour lines. The drawing is a
// brand illustration, separate from any data graphics in a completed brief.
function Horizon() {
  const lines = Array.from({ length: 22 }, (_, i) => i)
  return (
    <svg className="horizon" aria-hidden="true" viewBox="0 0 280 100">
      <defs>
        <linearGradient id="fade">
          <stop stopColor="white" stopOpacity="0" />
          <stop offset=".18" stopColor="white" />
          <stop offset=".82" stopColor="white" />
          <stop offset="1" stopColor="white" stopOpacity="0" />
        </linearGradient>
        <mask id="edges">
          <rect width="280" height="100" fill="url(#fade)" />
        </mask>
      </defs>
      <g mask="url(#edges)">
        <circle cx="151" cy="44" r="28" fill="var(--sun)" />
        <g stroke="currentColor" fill="var(--paper)" strokeWidth="1.1">
          {lines.map((i) => (
            <path key={i} d={`M0 ${62 + i} Q55 ${12 + i * 2.7} 125 ${54 + i * 1.5} T280 63 V110 H0 Z`} />
          ))}
          {lines.map((i) => (
            <path
              key={i}
              d={`M0 84 C117 ${84 - i * 0.04} 152 ${4 + i * 3.8} 280 ${57 + i * 1.25} V110 H0 Z`}
            />
          ))}
        </g>
        <g stroke="currentColor" fill="none" strokeWidth="1.6" strokeLinecap="round">
          <path d="M85 19q5-1 8 3 1-5 7-6M104 29q4-1 6 2 1-4 5-4" />
        </g>
      </g>
    </svg>
  )
}

const examples = [
  { Icon: ChartNoAxesColumn, text: 'Data Analyst in Bangalore' },
  { Icon: CodeXml, text: 'Senior Software Engineer in Austin, Texas' },
  { Icon: PenTool, text: 'Product Designer in London, UK' },
]
export function Intake({
  submit,
  busy,
  error,
}: {
  submit: (data: object) => void
  busy: boolean
  error: string
}) {
  const [text, set] = useState('')
  const [review, toggle] = useState(false)
  const [currency, prefer] = useState('')
  const area = useRef<HTMLTextAreaElement>(null)
  // A lost HTTP response can be retried without authorizing a second paid run.
  const previous = useRef({ fingerprint: '', id: '' })
  function start() {
    if (text.trim().length < 2 || busy) return
    const data = { request: text.trim(), review_plan: review, currency: currency || null }
    const fingerprint = JSON.stringify(data)
    if (fingerprint !== previous.current.fingerprint)
      previous.current = { fingerprint, id: crypto.randomUUID() }
    submit({ ...data, request_id: previous.current.id })
  }
  return (
    <div className="home">
      <Horizon />
      <h1>What role are you hiring for?</h1>
      <p>Explore hiring demand, pay, and skills from real job postings.</p>
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          start()
        }}
      >
        <textarea
          ref={area}
          aria-label="Hiring request"
          rows={3}
          required
          minLength={2}
          maxLength={1200}
          placeholder="Find senior data analysts in Bangalore…"
          value={text}
          onChange={(e) => set(e.target.value)}
          onKeyDown={(e) => {
            // Enter confirms an IME composition before it can submit a request.
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              e.currentTarget.form?.requestSubmit()
            }
          }}
        />
        <div className="flex items-center gap-3">
          <Popover.Root>
            <Popover.Trigger className="quiet">
              <SlidersHorizontal />
              {currency || 'Preferences'}
            </Popover.Trigger>
            <Popover.Portal>
              <Popover.Content
                aria-label="Preferences"
                sideOffset={10}
                collisionPadding={16}
                className="popover"
              >
                <label>
                  Preferred pay currency
                  <select value={currency} onChange={(e) => prefer(e.target.value)}>
                    <option value="">Use saved or local currency</option>
                    {'INR USD GBP EUR CAD AUD BRL CHF MXN NZD PLN SGD ZAR'.split(' ').map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </label>
                <p>
                  Saved when you start an analysis. Only salaries listed in this currency count toward
                  the pay range.
                </p>
              </Popover.Content>
            </Popover.Portal>
          </Popover.Root>
          <span className="divider" />
          <div className="flex items-center gap-2">
            <Switch.Root
              id="review"
              aria-label="Review plan"
              className="switch"
              checked={review}
              onCheckedChange={toggle}
            >
              <Switch.Thumb />
            </Switch.Root>
            <label htmlFor="review">Review plan</label>
          </div>
          <button
            type="submit"
            aria-label="Start analysis"
            title="Start analysis (Enter)"
            className="send ml-auto"
            disabled={busy || text.trim().length < 2}
          >
            <ArrowUp />
          </button>
        </div>
      </form>
      {error && <p role="alert">{error}</p>}
      <section className="examples">
        <h2>Try an example</h2>
        {examples.map(({ text, Icon }) => (
          <button
            type="button"
            key={text}
            onClick={() => {
              set(text)
              area.current?.focus()
            }}
          >
            <Icon />
            {text}
            <ArrowUpRight className="ml-auto" />
          </button>
        ))}
      </section>
    </div>
  )
}
