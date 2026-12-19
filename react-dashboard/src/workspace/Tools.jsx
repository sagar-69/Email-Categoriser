import React, { useEffect, useState } from 'react'
import {
  Search,
  Sparkles,
  Plus,
  LogOut,
  Download,
  Monitor,
  RefreshCw,
  ArrowUpRight,
  Sun,
  Moon,
} from 'lucide-react'
import { desktop, fmt } from './data'

export function Ask({ request, demo, emails, open, prefs }) {
  const [query, setQuery] = useState('')
  const [result, setResult] = useState()
  const [busy, setBusy] = useState(false)
  const [semantic, setSemantic] = useState(false)
  async function search(e) {
    e.preventDefault()
    const ask = e.nativeEvent.submitter?.value === 'ask'
    setBusy(true)
    try {
      if (demo) {
        const terms = query
          .toLowerCase()
          .split(/\W+/)
          .filter((t) => t.length > 3)
        const sources = emails.filter((m) =>
          terms.some((t) => (m.sender + ' ' + m.subject + ' ' + m.body).toLowerCase().includes(t)),
        )
        setResult({
          sources,
          notice: 'Demo searches sample messages. Connect Gmail and Ollama for AI answers.',
        })
      } else setResult(await request('search', { query, ask, semantic, model: prefs.model }))
    } catch (err) {
      setResult({ notice: err.message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="stack tool">
      <h2>What would you like to find?</h2>
      <p>Search your synced messages and attachments, or ask your local model a question.</p>
      <form className="stack" onSubmit={search}>
        <input
          type="search"
          required
          maxLength={500}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Which interviews need a reply?"
          aria-label="Search mail and attachments"
        />
        <label>
          <input type="checkbox" checked={semantic} onChange={() => setSemantic(!semantic)} /> Include
          related results with local embeddings
        </label>
        <div className="row">
          <button disabled={busy}>
            <Search />
            Search
          </button>
          <button disabled={busy} className="primary" value="ask">
            <Sparkles />
            Ask AI
          </button>
        </div>
      </form>
      {busy ? (
        <p role="status">Searching your mailbox…</p>
      ) : (
        result && (
          <>
            <p>{result.notice}</p>
            {result.answer && <aside className="body">{result.answer}</aside>}
            {result.sources?.length === 0 && <p>No matching mail. Try a shorter search.</p>}
            {result.sources?.map((s, i) => (
              <button className="source" key={i} onClick={() => open(emails.find((m) => m.id === s.id))}>
                <strong>
                  [{i + 1}] {s.subject}
                </strong>
                <small>
                  {s.sender} · {fmt(s.received_at)} {s.filename}
                </small>
                {s.snippet}
              </button>
            ))}
          </>
        )
      )}
    </div>
  )
}
export function Settings({
  prefs,
  change,
  account,
  accounts,
  signIn,
  logout,
  add,
  notify,
  request,
  sync,
  running,
}) {
  const [models, setModels] = useState([])
  const [info, setInfo] = useState('')
  const [download, setDownload] = useState('llama3.2:3b')
  const [busy, setBusy] = useState(false)
  const demo = account.demo
  async function load() {
    if (demo) return
    try {
      const r = await request('models')
      setModels(r.models.filter((m) => !m.name.includes('cloud')))
      setInfo('Default model · ' + r.current)
    } catch (e) {
      setInfo(e.message)
    }
  }
  useEffect(() => {
    load()
  }, [])
  async function install() {
    if (
      !confirm(
        'Download ' + download + ' using Ollama? This can use several GB of storage and network data.',
      )
    )
      return
    setBusy(true)
    try {
      await request('models/install', { name: download })
      await load()
      notify('Model installed. Select it to classify email.')
    } catch (e) {
      notify(e.message)
    } finally {
      setBusy(false)
    }
  }
  async function notifications() {
    if (!prefs.notifications && !desktop) {
      if (!window.Notification || (await Notification.requestPermission()) !== 'granted') {
        notify('Notifications unavailable. Check browser permissions.')
        return
      }
    }
    change({ notifications: !prefs.notifications })
  }
  return (
    <div className="stack tool">
      <h2>Accounts</h2>
      {accounts.map((a) => (
        <button key={a.email} disabled={a === account} onClick={() => signIn(a)}>
          {a.demo ? 'Demo inbox' : a.email} {a === account ? '· Active' : '· Switch'}
        </button>
      ))}
      <div className="row">
        <button onClick={add}>
          <Plus />
          Connect Gmail
        </button>
        <button onClick={logout}>
          <LogOut />
          {demo ? 'Leave demo' : 'Sign out'}
        </button>
        {!demo && (
          <button
            className="danger"
            onClick={async () => {
              if (
                confirm(
                  'Remove saved Gmail access for this account? Imported data remains on this device.',
                )
              )
                try {
                  await request('auth/accounts/' + encodeURIComponent(account.email), null, 'DELETE')
                  logout()
                } catch (e) {
                  notify(e.message)
                }
            }}
          >
            Disconnect
          </button>
        )}
      </div>
      <h2>Appearance</h2>
      <div className="row">
        {[
          ['light', Sun],
          ['dark', Moon],
          ['system', Monitor],
        ].map(([t, Icon]) => (
          <button key={t} aria-pressed={prefs.theme === t} onClick={() => change({ theme: t })}>
            <Icon />
            {t}
          </button>
        ))}
      </div>
      <h2>Mail & reminders</h2>
      <small>
        Opening a message marks it read in Inbox Intel only. Tasks, stars and snoozes stay local. Keep the
        app running to sync and receive reminders.
      </small>
      <label>
        <input type="checkbox" checked={prefs.notifications} onChange={notifications} /> Reminders and a
        daily briefing after 9 AM
      </label>
      {demo ? (
        <p>
          Sample data resets when you leave the demo. Connect Gmail to import mail and configure Ollama.
        </p>
      ) : (
        <>
          <label>
            <input type="checkbox" checked={prefs.auto} onChange={() => change({ auto: !prefs.auto })} />{' '}
            Sync every 10 minutes while open
          </label>
          <div className="row">
            <button disabled={running} onClick={() => sync({ history: true })}>
              <Download />
              Import last 90 days
            </button>
            <button disabled={running} onClick={() => sync({ reclassify: true })}>
              <RefreshCw />
              Reclassify latest 200
            </button>
          </div>
          <h2>Local AI</h2>
          <small>{info}</small>
          <label>
            Local language model
            <select value={prefs.model} onChange={(e) => change({ model: e.target.value })}>
              <option value="">Use default</option>
              {models.map((m) => (
                <option key={m.name}>{m.name}</option>
              ))}
            </select>
          </label>
          <div className="row">
            <a href="https://ollama.com/download" target={desktop ? '_self' : '_blank'} rel="noreferrer">
              Get Ollama <ArrowUpRight />
            </a>
            <button onClick={load}>Check again</button>
          </div>
          <label>
            Install with Ollama
            <select value={download} onChange={(e) => setDownload(e.target.value)}>
              <option value="llama3.2:1b">Light · Llama 3.2 1B</option>
              <option value="llama3.2:3b">Balanced · Llama 3.2 3B</option>
              <option value="llama3">Llama 3 8B</option>
              <option value="nomic-embed-text">Embeddings · Nomic Embed Text</option>
            </select>
          </label>
          <button disabled={busy} onClick={install}>
            {busy ? 'Downloading…' : 'Download selected model'}
          </button>
        </>
      )}
    </div>
  )
}
