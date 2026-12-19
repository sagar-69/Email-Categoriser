import { useMemo, useState } from 'react'
import {
  ArrowUpRight,
  Bell,
  Check,
  ChevronRight,
  Clock3,
  Download,
  FileText,
  Inbox,
  ListChecks,
  Send,
  Sparkles,
  Trash2,
  WandSparkles,
} from 'lucide-react'
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, ResponsiveContainer, Tooltip } from 'recharts'
import { dimensions, groups, label, summarize, csv } from './insightData.mjs'
import './insights.css'

function exportCsv(inbox) {
  const file = URL.createObjectURL(new Blob(['\ufeff', csv(inbox)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = file
  a.download = 'inbox-intel.csv'
  a.click()
  setTimeout(() => URL.revokeObjectURL(file), 30000)
}

async function exportReport(days, stats) {
  const [{ jsPDF }, { autoTable }] = await Promise.all([import('jspdf'), import('jspdf-autotable')])
  const doc = new jsPDF()
  doc.setTextColor('#102A23')
  doc.setFontSize(20)
  doc.text('Inbox Intel', 15, 20)
  doc.setFontSize(11)
  doc.text('Mailbox summary for the past ' + days + ' days', 15, 30)
  const rows = Object.entries(dimensions).flatMap(([key, title]) =>
    groups(stats.inbox, key).map(([name, items]) => [title, label(name), items.length]),
  )
  autoTable(doc, {
    startY: 38,
    head: [['Category', 'Metric', 'Value']],
    headStyles: { fillColor: '#047857' },
    body: [
      ['Activity', 'Received', stats.inbox.length],
      ['Activity', 'Sent', stats.sent],
      ['Activity', 'Open tasks', stats.actionable],
      ['Activity', 'Average time to reply', stats.replies ? stats.average : 'No paired replies'],
      ['Review', 'Messages checked', stats.reviewed],
      ['Review', 'Labels changed on review', stats.corrections],
      ...rows,
      ...stats.daily.map((d) => ['Daily volume', d.day, d.received + ' received / ' + d.sent + ' sent']),
    ],
  })
  doc.save('inbox-summary.pdf')
}

export function Analytics({ emails, open }) {
  const [days, setDays] = useState(30)
  const [field, setField] = useState('action_label')
  const [selected, setSelected] = useState(null)
  const [exportError, setExportError] = useState('')
  const stats = useMemo(() => summarize(emails, days), [emails, days])
  const rows = groups(stats.inbox, field)
  const total = rows.reduce((sum, [, mails]) => sum + mails.length, 0)
  const selectedRows = rows.find(([key]) => key === selected)?.[1]
  return (
    <div className="insights">
      <div className="insights-content">
        <div className="ins-toolbar">
          <div className="ins-row">
            {[7, 30, 90].map((span) => (
              <button
                key={span}
                aria-pressed={days === span}
                onClick={() => {
                  setDays(span)
                  setSelected(null)
                }}
              >
                {span} days
              </button>
            ))}
          </div>
          <div className="ins-row">
            <button onClick={() => exportCsv(stats.inbox)} title="Export received email details">
              <Download size={15} /> CSV
            </button>
            <button
              onClick={() => {
                setExportError('')
                exportReport(days, stats).catch(() => setExportError('Could not create the PDF report.'))
              }}
              title="Export aggregate summary"
            >
              <FileText size={15} /> PDF
            </button>
          </div>
        </div>
        {exportError && <p role="alert">{exportError}</p>}
        <div className="ins-kpis">
          {[
            [Inbox, 'Received', stats.inbox.length],
            [Send, 'Sent', stats.sent],
            [ListChecks, 'Open tasks', stats.actionable],
            [Clock3, 'Avg. reply time', stats.average],
          ].map(([Icon, name, value]) => (
            <div key={name}>
              <span>
                <Icon size={16} />
                {name}
              </span>
              <b>{value}</b>
            </div>
          ))}
        </div>
        <div className="ins-block">
          <div className="ins-toolbar">
            <h3>Mail volume</h3>
            <div className="ins-row">
              <span>
                <i /> Received
              </span>
              <span>
                <i className="ins-sent" /> Sent
              </span>
            </div>
          </div>
          <ResponsiveContainer width="100%" height={195}>
            <BarChart
              data={stats.daily}
              margin={{ top: 10, right: 8, bottom: 0, left: -30 }}
              accessibilityLayer
            >
              <CartesianGrid stroke="var(--line)" vertical={false} />
              <XAxis
                dataKey="day"
                tickLine={false}
                axisLine={false}
                minTickGap={24}
                fontSize={11}
                stroke="var(--muted)"
              />
              <YAxis
                allowDecimals={false}
                tickLine={false}
                axisLine={false}
                fontSize={11}
                stroke="var(--muted)"
              />
              <Tooltip
                cursor={{ fill: 'var(--soft)' }}
                contentStyle={{
                  borderRadius: 12,
                  background: 'var(--panel)',
                  border: '1px solid var(--line)',
                }}
                itemStyle={{ color: 'var(--ink)' }}
              />
              <Bar
                dataKey="received"
                name="Received"
                stackId="messages"
                maxBarSize={32}
                fill="var(--accent)"
                isAnimationActive={false}
              />
              <Bar
                dataKey="sent"
                name="Sent"
                stackId="messages"
                maxBarSize={32}
                fill="#7dd5b3"
                radius={[3, 3, 0, 0]}
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
          <p>
            Based on synced messages.{' '}
            {stats.replies
              ? 'Reply time uses ' + stats.replies + ' matched replies in this period.'
              : 'Reply time appears when incoming and sent messages share a thread.'}
          </p>
        </div>
        <div className="ins-block">
          <div className="ins-toolbar">
            <h3>Received mail</h3>
            <select
              aria-label="Group emails by"
              value={field}
              onChange={(e) => {
                setField(e.target.value)
                setSelected(null)
              }}
            >
              {Object.entries(dimensions).map(([key, name]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          {!rows.length && <p>No matching mail for this period.</p>}
          {rows.map(([key, items]) => (
            <button
              className="ins-dist"
              key={key}
              aria-expanded={key === selected}
              onClick={() => setSelected(key === selected ? null : key)}
            >
              <strong>{label(key)}</strong>
              <span>
                <i style={{ width: (items.length / total) * 100 + '%' }} />
              </span>
              <b>{items.length}</b>
              <ChevronRight size={15} />
            </button>
          ))}
          {selectedRows && (
            <div className="ins-items">
              {selectedRows.map((m) => (
                <button key={m.id} onClick={() => open(m)}>
                  <span>{m.subject || '(No subject)'}</span>
                  <ArrowUpRight size={16} />
                </button>
              ))}
            </div>
          )}
          <p>
            {stats.reviewed
              ? stats.corrections + ' of ' + stats.reviewed + ' reviewed emails had label corrections.'
              : 'Review an email’s labels to start tracking corrections.'}
          </p>
        </div>
      </div>
    </div>
  )
}

const examples = [
  ['Subject contains interview mark urgent', 'interview', { priority_label: 'URGENT' }],
  ['Subject contains invoice mark finance', 'invoice', { dept_label: 'FINANCE' }],
  ['Subject contains portfolio star', 'portfolio', { starred: true }],
  [
    'Whenever I receive an interview invitation, mark it as urgent and remind me one day before',
    'interview invitation',
    { priority_label: 'URGENT', remind_hours: 24 },
  ],
]

function effects(action) {
  return Object.entries(action)
    .map(([key, value]) =>
      key === 'remind_hours'
        ? 'Remind ' + value + 'h before due date'
        : key === 'starred'
          ? 'Star'
          : label(value),
    )
    .join(' · ')
}

export function Rules({ emails, rules = [], request, refresh, demo, notify, sample, setSample }) {
  const [text, setText] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState(null)

  const saved = demo ? sample : rules
  const matches = new Set(result?.matches)
  function write(text) {
    setText(text)
    setResult(null)
    setError('')
  }
  async function run(operation) {
    setError('')
    setBusy(true)
    try {
      await operation()
    } catch (e) {
      setError(e.message || 'Could not save changes.')
    } finally {
      setBusy(false)
    }
  }
  function preview() {
    run(async () => {
      if (demo) {
        const example = examples.find(([line]) => line === text)
        if (!example) throw new Error('Choose a sample rule to preview in demo mode.')
        setResult({
          action: example[2],
          matches: emails
            .filter((m) => !m.is_sent && m.subject?.toLowerCase().includes(example[1]))
            .map((m) => m.id),
        })
      } else setResult(await request('workspace/rules', { text, preview: true }))
    })
  }
  function save() {
    run(async () => {
      if (demo)
        setSample([...sample, { text, id: Date.now(), action: result.action, matches: result.matches }])
      else await request('workspace/rules', { text, preview: false })
      write('')
      if (!demo) await refresh()
      notify(demo ? 'Rule added to this preview' : 'Rule saved')
    })
  }
  function remove(id) {
    run(async () => {
      if (demo) setSample(sample.filter((r) => r.id !== id))
      else {
        await request('workspace/rules/' + id, null, 'DELETE')
        await refresh()
      }
      setRemoving(null)
      notify('Rule removed')
    })
  }
  return (
    <div className="insights">
      <div className="insights-content">
        <div className="ins-block">
          <h3>
            <WandSparkles size={18} /> Create a rule
          </h3>
          <p>
            {demo
              ? 'Choose a sample to try. Rules apply to sample messages until you leave the demo.'
              : 'Match a sender, domain or phrase in a subject. Rules apply locally to current and future mail.'}
          </p>
          <div className="ins-examples">
            {examples.map(([line], i) => (
              <button key={line} disabled={busy} onClick={() => write(line)} aria-pressed={text === line}>
                {i === 3 ? <Bell size={14} /> : <Sparkles size={14} />}
                {['Urgent interviews', 'Finance', 'Star portfolios', 'Interview reminder'][i]}
              </button>
            ))}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              preview()
            }}
          >
            <textarea
              aria-label="Rule description"
              maxLength={300}
              placeholder="From @example.org mark urgent"
              value={text}
              disabled={busy}
              rows={3}
              onChange={(e) => write(e.target.value)}
            />
            {!result && (
              <button className="ins-action" disabled={busy || !text.trim()}>
                Preview matches <ChevronRight size={16} />
              </button>
            )}
          </form>
          {result && (
            <div aria-live="polite">
              <div className="ins-toolbar">
                <strong>
                  {matches.size} matching {matches.size === 1 ? 'email' : 'emails'}
                </strong>
                <span>{effects(result.action)}</span>
              </div>
              <div className="ins-items">
                {emails
                  .filter((m) => matches.has(m.id))
                  .slice(0, 8)
                  .map((m) => (
                    <div key={m.id}>{m.subject || '(No subject)'}</div>
                  ))}
              </div>
              <button className="ins-action" disabled={busy} onClick={save}>
                <Check size={16} /> Save rule
              </button>
            </div>
          )}
          {error && <p role="alert">{error}</p>}
        </div>
        <div className="ins-block">
          <h3>Saved rules · {saved.length}</h3>
          <p>Newer rules take priority. Individual edits always win.</p>
          {[...saved].reverse().map((r) => (
            <div className="ins-toolbar ins-rule" key={r.id}>
              <div>
                <strong>{r.text}</strong>
                <p>{effects(r.action)}</p>
              </div>
              {removing === r.id ? (
                <div className="ins-row">
                  <button disabled={busy} onClick={() => setRemoving(null)}>
                    Cancel
                  </button>
                  <button disabled={busy} onClick={() => remove(r.id)}>
                    Remove
                  </button>
                </div>
              ) : (
                <button
                  disabled={busy}
                  aria-label={'Remove rule ' + r.text}
                  onClick={() => setRemoving(r.id)}
                >
                  <Trash2 size={16} />
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
