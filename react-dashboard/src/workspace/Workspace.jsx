import React, { useEffect, useRef, useState, useCallback, lazy, Suspense } from 'react'
import {
  Inbox,
  Sun,
  Star,
  Clock,
  CheckCheck,
  Send,
  ListChecks,
  CalendarDays,
  BriefcaseBusiness,
  Hourglass,
  ChartNoAxesCombined,
  Paperclip,
  Settings2,
  Users,
  ShieldAlert,
  Search,
  SquarePen,
  RefreshCw,
  ArrowUpRight,
  X,
  Workflow,
  Newspaper,
  Wallet,
  ChevronRight,
  PanelLeft,
  Sparkles,
  ArrowDownWideNarrow,
} from 'lucide-react'
import { call, desktop, examples, visible, fmt, title } from './data'
import { Brand } from './Session'
import { Reader, Avatar, Button, Compose, Edit, Summary } from './Reader'
import { Settings, Ask } from './Tools'
const Career = lazy(() => import('./Career'))
const Analytics = lazy(() => import('./Insights').then((x) => ({ default: x.Analytics })))
const Rules = lazy(() => import('./Insights').then((x) => ({ default: x.Rules })))

const groups = [
  ['Mail', { Inbox, Today: Sun, Starred: Star, Snoozed: Clock, Sent: Send, Done: CheckCheck }],
  [
    'Workspace',
    {
      Tasks: ListChecks,
      'Follow-ups': Hourglass,
      Calendar: CalendarDays,
      Applications: BriefcaseBusiness,
      Files: Paperclip,
    },
  ],
  [
    'Intelligence',
    { 'Ask AI': Sparkles, Rules: Workflow, Analytics: ChartNoAxesCombined, Review: ShieldAlert },
  ],
  ['Collections', { HR: Users, Finance: Wallet, Subscriptions: Newspaper }],
]
const icons = Object.assign({ Settings: Settings2 }, ...groups.map((g) => g[1]))
const isTool = (view) => ['Settings', 'Applications', 'Ask AI', 'Rules', 'Analytics'].includes(view)
const defaults = { theme: 'system', model: '', auto: true, notifications: false, width: 392 }
function usePrefs() {
  const [ready, setReady] = useState(!desktop)
  const [prefs, set] = useState(() => ({
    ...defaults,
    ...JSON.parse(localStorage.getItem('ii-prefs') || '{}'),
  }))
  useEffect(() => {
    let active = true
    if (desktop)
      call('desktop/preferences')
        .then((data) => {
          if (active) set({ ...defaults, ...data })
        })
        .catch(() => {})
        .finally(() => {
          if (active) setReady(true)
        })
    return () => {
      active = false
    }
  }, [])
  function change(delta) {
    const p = { ...prefs, ...delta }
    set(p)
    if (desktop) call('desktop/preferences', null, p).catch(() => {})
    else localStorage.setItem('ii-prefs', JSON.stringify(p))
  }
  return [prefs, change, ready]
}
function useReminders({ emails, notifications, demo, notify, now, owner }) {
  useEffect(() => {
    if (!notifications || demo || !emails.length) return
    const sent = []
    function once(key, body) {
      const id = 'reminder:' + owner + ':' + key
      if (localStorage.getItem(id)) return
      localStorage.setItem(id, '1')
      sent.push(body)
    }
    const date = new Date(now)
    if (date.getHours() >= 9)
      once(
        date.toDateString(),
        emails.filter((m) => visible(m, 'Today')).length + ' messages need attention today.',
      )
    for (const m of emails) {
      if (m.done || Date.parse(m.snooze_until) > now) continue
      const at = m.reminder_at || m.follow_up_at || m.due_at
      if (Date.parse(at) <= now && now - Date.parse(at) < 86400000) once(m.id + at, m.task || m.subject)
    }
    if (sent.length) {
      const body = sent.join(' · ').slice(0, 480)
      if (desktop) call('desktop/notify', null, { title: 'Inbox Intel', body }).catch(() => notify(body))
      else if (window.Notification?.permission === 'granted') new Notification('Inbox Intel', { body })
    }
  }, [now, emails, notifications, demo, owner])
}

function Modal({ children, close, label }) {
  const ref = useRef()
  useEffect(() => {
    const d = ref.current
    d.showModal()
    return () => d.close()
  }, [])
  return (
    <dialog
      aria-label={label}
      ref={ref}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="modal">
        <Button label="Close" icon={X} onClick={close} />
        {children}
      </div>
    </dialog>
  )
}
function Commands({ go, compose, emails, open }) {
  const [term, setTerm] = useState('')
  const commands = [
    ['Compose', SquarePen, () => compose()],
    ...Object.entries(icons).map(([name, icon]) => [name, icon, () => go(name)]),
    ...emails.map((m) => [m.subject + ' · ' + m.sender, Inbox, () => open(m)]),
  ]
  const options = commands
    .filter(([name]) => name.toLowerCase().includes(term.toLowerCase()))
    .slice(0, 18)
  return (
    <div className="stack command">
      <h2>Quick actions</h2>
      <input
        autoFocus
        placeholder="Find a message or action…"
        value={term}
        onChange={(e) => setTerm(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') options[0]?.[2]()
        }}
      />
      {options.map(([name, Icon, run], i) => (
        <button key={i} onClick={run}>
          <Icon />
          {name}
        </button>
      ))}
      {!options.length && <p>No matches.</p>}
    </div>
  )
}
function MailRow({ m, current, view, open }) {
  const name = m.is_sent ? 'To ' + (m.recipient || 'recipient') : m.sender || m.sender_email
  const time =
    new Date(m.received_at).toDateString() === new Date().toDateString()
      ? { hour: 'numeric', minute: '2-digit' }
      : { month: 'short', day: 'numeric' }
  const tag =
    m.priority_label === 'URGENT'
      ? 'Urgent'
      : m.needs_review
        ? 'Review'
        : m.task
          ? 'Task'
          : m.job?.stage || title(m.hr_category || m.email_type_label)
  return (
    <button className="mailrow" aria-current={current ? 'true' : undefined} onClick={() => open(m)}>
      <Avatar name={name} />
      <span className="summary">
        <span className="from">
          <strong>{name}</strong>
          <small>{fmt(m.received_at, time)}</small>
        </span>
        <span className="subject">{m.subject || '(No subject)'}</span>
        <span className="preview">
          {view === 'Files' ? m.attachments.map((a) => a.filename).join(', ') : m.task || m.snippet}
        </span>
        <span className="tags">
          {tag && <em className={tag === 'Urgent' ? 'hot' : ''}>{tag}</em>}
          {m.starred && <Star className="gold" />}
          {!!m.attachments?.length && <Paperclip />}
          {fmt(view === 'Snoozed' ? m.snooze_until : m.due_at || m.follow_up_at || m.reminder_at)}
          {!m.is_read && <i aria-label="Unread" />}
        </span>
      </span>
    </button>
  )
}

export default function Workspace({ account, accounts, signIn, logout, add }) {
  const demo = !!account.demo
  const [{ emails, rules }, setData] = useState(() => ({ emails: demo ? examples() : [], rules: [] }))
  const [prefs, change, ready] = usePrefs()
  const [now, setNow] = useState(Date.now)
  const [job, setJob] = useState({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [view, setView] = useState('Inbox')
  const [selected, select] = useState(null)
  const [drawer, setDrawer] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('All')
  const [sort, setSort] = useState('Recent')
  const [limit, setLimit] = useState(80)
  const [modal, show] = useState(null)
  const [queued, setQueued] = useState(null)
  const [sampleRules, setSampleRules] = useState([])
  const [loading, setLoading] = useState(!demo)
  const timer = useRef()
  const version = useRef(0)
  const pane = useRef()
  function notify(text) {
    clearTimeout(timer.current)
    setNotice(text)
    timer.current = setTimeout(() => setNotice(''), 5200)
  }
  const request = useCallback(
    (path, body, method) => call(path, account.token, body, method),
    [account.token],
  )
  const refresh = useCallback(async () => {
    if (demo) return
    const rev = ++version.current
    try {
      const data = await request('workspace')
      if (rev === version.current) {
        setData(data)
        setError('')
      }
    } catch (e) {
      setError(e.status === 401 ? 'Session expired. Reconnect Gmail in Settings.' : e.message)
    } finally {
      setLoading(false)
    }
  }, [demo, request])
  async function sync(options = {}) {
    if (demo) {
      notify('Sample inbox · Connect Gmail in Settings to sync.')
      return
    }
    try {
      setJob(await request('sync', { model: prefs.model, ...options }))
    } catch (e) {
      setError(e.message)
    }
  }
  useEffect(() => {
    if (!demo) refresh()
    const t = setInterval(() => setNow(Date.now()), 30000)
    return () => {
      clearInterval(t)
      clearTimeout(timer.current)
    }
  }, [])
  useEffect(() => {
    if (demo || !prefs.auto || !ready) return
    const kickoff = setTimeout(() => sync(), 300)
    const t = setInterval(() => sync(), 600000)
    return () => {
      clearTimeout(kickoff)
      clearInterval(t)
    }
  }, [prefs.auto, prefs.model, ready])
  useEffect(() => {
    if (!job.running) return
    const t = setTimeout(async () => {
      try {
        const status = await request('sync')
        if (!status.running || status.imported !== job.imported || status.processed !== job.processed)
          await refresh()
        setJob(status)
        if (!status.running && !status.error && !status.notice) notify('Mailbox updated')
      } catch (e) {
        setJob({ error: e.message })
      }
    }, 2200)
    return () => clearTimeout(t)
  }, [job])
  useEffect(() => {
    if (!queued) return
    const t = setInterval(async () => {
      try {
        const status = await request('pending-sends/' + queued.queue_id)
        if (!['scheduled', 'sending'].includes(status.status)) {
          setQueued(null)
          notify('Reply status · ' + status.status)
        }
      } catch (e) {
        notify(e.message)
        setQueued(null)
      }
    }, 1500)
    return () => clearInterval(t)
  }, [queued])
  useReminders({ emails, notifications: prefs.notifications, demo, notify, now, owner: account.email })
  function demoRules(next) {
    setSampleRules(next)
    setData((d) => ({
      ...d,
      emails: d.emails.map((m) => {
        const { sampleOriginal, ...rest } = m
        const base = { ...rest, ...sampleOriginal }
        const applied = {}
        for (const rule of next) if (rule.matches.includes(m.id)) Object.assign(applied, rule.action)
        if (applied.remind_hours && m.due_at)
          applied.reminder_at = new Date(
            Date.parse(m.due_at) - applied.remind_hours * 3600000,
          ).toISOString()
        const original = Object.fromEntries(Object.keys(applied).map((k) => [k, base[k]]))
        return { ...base, ...applied, sampleOriginal: original }
      }),
    }))
  }
  const current = emails.find((m) => m.id === selected)
  const tool = isTool(view)
  function close() {
    show(null)
  }
  function go(next) {
    setView(next)
    select(null)
    setDrawer(false)
    setQuery('')
    setFilter('All')
    setLimit(80)
    setSort(['Calendar', 'Tasks', 'Follow-ups', 'Today'].includes(next) ? 'Due first' : 'Recent')
    close()
  }
  function compose(m, forward = false) {
    show({ type: 'compose', m, forward })
  }
  function open(m) {
    if (!m) return
    close()
    select(m.id)
    if (!m.is_read) {
      setData((d) => ({
        ...d,
        emails: d.emails.map((x) => (x.id === m.id ? { ...x, is_read: true } : x)),
      }))
      if (!demo)
        request('emails/' + m.id + '/read', null, 'PATCH').catch((e) => {
          notify(e.message)
          refresh()
        })
    }
  }
  async function patch(m, changes) {
    try {
      if (demo)
        setData((d) => ({
          ...d,
          emails: d.emails.map((x) => (x.id === m.id ? { ...x, ...changes } : x)),
        }))
      else {
        await request('workspace/emails/' + m.id, changes, 'PATCH')
        await refresh()
      }
      if (changes.done !== undefined || changes.snooze_until !== undefined) select(null)
      notify(
        changes.done
          ? 'Marked done'
          : changes.snooze_until
            ? 'Snoozed until ' + fmt(changes.snooze_until)
            : 'Changes saved',
      )
      return true
    } catch (e) {
      notify(e.message)
      return false
    }
  }
  useEffect(() => {
    const quick = () => show('commands')
    function key(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        quick()
      }
      if (e.key === 'Escape' && !modal) {
        setDrawer(false)
        select(null)
      }
    }
    window.addEventListener('keydown', key)
    window.addEventListener('inbox:quick', quick)
    return () => {
      window.removeEventListener('keydown', key)
      window.removeEventListener('inbox:quick', quick)
    }
  }, [modal])
  const matches = (m) =>
    [m.sender, m.sender_email, m.subject, m.snippet, m.body, m.task].some((x) =>
      x?.toLowerCase().includes(query.toLowerCase()),
    )
  const inbox = emails.filter((m) => visible(m, 'Inbox', now))
  const counts = { Inbox: inbox.filter((m) => !m.is_read).length }
  for (const v of ['Tasks', 'Follow-ups', 'Review'])
    counts[v] = emails.filter((m) => visible(m, v, now)).length
  const rows = emails.filter(
    (m) =>
      visible(m, view, now) &&
      (!query || matches(m)) &&
      (filter === 'All' ||
        (filter === 'Unread'
          ? !m.is_read || m.id === selected
          : filter === 'Priority'
            ? m.priority_label === 'URGENT'
            : !!m.attachments?.length)),
  )
  const due = (m) => Date.parse(m.due_at || m.follow_up_at || m.reminder_at) || Infinity
  if (sort === 'Due first') rows.sort((a, b) => due(a) - due(b))
  if (sort === 'Oldest') rows.reverse()
  const active = current
  const closeReader = () => select(null)
  function resize(e) {
    const start = pane.current.getBoundingClientRect().left
    function move(ev) {
      pane.current.style.setProperty('--list', Math.min(580, Math.max(315, ev.clientX - start)) + 'px')
    }
    function up(ev) {
      window.removeEventListener('pointermove', move)
      change({ width: Math.min(580, Math.max(315, ev.clientX - start)) })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up, { once: true })
  }
  const shared = {
    demo,
    request,
    notify,
    emails,
    open,
    refresh,
    account,
    accounts,
    signIn,
    add,
    logout,
    sync,
    change,
    prefs,
    running: job.running,
  }
  const note = notice && (
    <div className="toast" role="status">
      {notice}
    </div>
  )
  const reader = active && (
    <Reader
      {...shared}
      key={active.id}
      m={active}
      {...{ show, patch, compose }}
      back={closeReader}
      thread={
        active.thread_id
          ? emails.filter((m) => m.thread_id === active.thread_id && m.id !== active.id)
          : []
      }
    />
  )

  return (
    <div
      className={
        'shell ' + (collapsed ? 'collapsed ' : '') + (drawer ? 'drawer ' : '') + (active ? 'reading' : '')
      }
      data-theme={prefs.theme}
    >
      {drawer && (
        <button className="shade" onClick={() => setDrawer(false)} aria-label="Close navigation" />
      )}
      <nav className="rail">
        <Brand />
        <button
          className="primary compose"
          onClick={() => {
            setDrawer(false)
            compose()
          }}
        >
          <SquarePen />
          Compose
        </button>
        <div className="routes">
          {groups.map(([label, items]) => (
            <section key={label}>
              <h4>{label}</h4>
              {Object.entries(items).map(([name, Icon]) => (
                <button
                  key={name}
                  aria-current={view === name ? 'page' : undefined}
                  onClick={() => go(name)}
                >
                  <Icon />
                  {name}
                  {!!counts[name] && <b>{counts[name]}</b>}
                </button>
              ))}
            </section>
          ))}
        </div>
        <button className="profile" onClick={() => go('Settings')}>
          <Avatar name={account.name || account.email} />
          <span>
            <strong>{account.name || account.email}</strong>
            <small>{demo ? 'Demo inbox' : account.email}</small>
          </span>
          <Settings2 />
        </button>
      </nav>
      <main className="desk">
        <header className="top">
          <Button
            label="Toggle navigation"
            icon={PanelLeft}
            onClick={() => (window.innerWidth <= 960 ? setDrawer(!drawer) : setCollapsed(!collapsed))}
          />
          <button className="quick" onClick={() => show('commands')}>
            <Search />
            Search or run a command <kbd>⌘ K</kbd>
          </button>
          <div className="spacer" />
          {!demo && (
            <Button label="Sync now" disabled={job.running} icon={RefreshCw} onClick={() => sync()} />
          )}
          <button className="ask" onClick={() => go('Ask AI')}>
            <Sparkles />
            Ask AI
          </button>
          <Button label="Settings" icon={Settings2} onClick={() => go('Settings')} />
        </header>
        {job.running && (
          <div className="banner" role="status">
            {job.total
              ? 'Classifying ' + job.processed + ' / ' + job.total
              : 'Syncing · ' + job.imported + ' imported'}
          </div>
        )}
        {(error || job.error || job.notice) && (
          <div className="banner" role="alert">
            {error || job.error || job.notice}{' '}
            <button
              onClick={() => {
                setError('')
                setJob({})
              }}
            >
              Dismiss
            </button>
          </div>
        )}
        {tool ? (
          <div className="toolwrap" key={view}>
            <h1>{view}</h1>
            <Suspense fallback={<p>Loading…</p>}>
              {view === 'Settings' ? (
                <Settings {...shared} />
              ) : view === 'Applications' ? (
                <Career {...shared} />
              ) : view === 'Analytics' ? (
                <Analytics {...shared} />
              ) : view === 'Ask AI' ? (
                <Ask {...shared} />
              ) : (
                <Rules {...shared} rules={rules} sample={sampleRules} setSample={demoRules} />
              )}
            </Suspense>
          </div>
        ) : (
          <div className="split" ref={pane} style={{ '--list': prefs.width + 'px' }}>
            <div className="list">
              <div className="listhead">
                <div className="row">
                  <h1>{view}</h1>
                  <span className="count">{rows.length}</span>
                  <div className="spacer" />
                  <label className="sort" title="Sort messages">
                    <ArrowDownWideNarrow />
                    <select
                      aria-label="Sort messages"
                      value={sort}
                      onChange={(e) => setSort(e.target.value)}
                    >
                      {['Recent', 'Due first', 'Oldest'].map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  </label>
                </div>
                {view === 'Today' && (
                  <div className="mobileBrief">
                    <strong>Today’s briefing</strong> · {rows.length} to review
                    {!demo && <Summary {...{ request, prefs, notify, emails, open }} />}
                  </div>
                )}
                {view === 'HR' && !demo && (
                  <button disabled={job.running} onClick={() => sync({ mode: 'hr' })}>
                    Classify HR mail
                  </button>
                )}
                <div className="search">
                  <Search />
                  <input
                    type="search"
                    placeholder="Search messages"
                    aria-label="Search messages"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </div>
                <div className="filters">
                  {['All', 'Unread', 'Priority', 'Files'].map((f) => (
                    <button
                      key={f}
                      aria-pressed={filter === f}
                      onClick={() => {
                        setFilter(f)
                        select(null)
                      }}
                    >
                      {f}
                    </button>
                  ))}
                </div>
              </div>
              <div className="rows" key={view + filter + query}>
                {rows.slice(0, limit).map((m) => (
                  <MailRow key={m.id} m={m} view={view} current={active?.id === m.id} open={open} />
                ))}
                {rows.length > limit && <button onClick={() => setLimit(limit + 80)}>Load more</button>}
                {!rows.length && (
                  <div className="empty">
                    <Inbox />
                    <h3>
                      {loading
                        ? 'Loading messages…'
                        : query || filter !== 'All'
                          ? 'No matches'
                          : 'Nothing here yet'}
                    </h3>
                    {!demo && !emails.length && !loading && (
                      <button disabled={job.running} onClick={() => sync()}>
                        Sync Gmail
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
            <div className="handle" onPointerDown={resize} />
            {reader || <Briefing {...shared} go={go} now={now} />}
          </div>
        )}
      </main>
      <div className="bottom">
        {['Inbox', 'Today', 'Compose', 'Tasks', 'Applications'].map((name) => {
          const Icon = icons[name] || SquarePen
          return (
            <button
              key={name}
              aria-label={name}
              aria-current={view === name ? 'page' : undefined}
              onClick={() => (name === 'Compose' ? compose() : go(name))}
            >
              <Icon />
              {name === 'Applications' ? 'Jobs' : name === 'Compose' ? '' : name}
            </button>
          )
        })}
      </div>
      {tool && active && <div className="overlayReader">{reader}</div>}
      {queued && (
        <div className="undo">
          Reply queued{' '}
          <button
            onClick={async () => {
              try {
                await request('pending-sends/' + queued.queue_id + '/cancel', {})
                notify('Cancelled. Draft remains in Gmail.')
              } catch (e) {
                notify(e.message)
              }
              setQueued(null)
            }}
          >
            Undo
          </button>
        </div>
      )}
      {modal ? (
        <Modal close={close} label={modal.type || modal}>
          {modal === 'commands' ? (
            <Commands {...{ go, compose, emails, open }} />
          ) : modal.type === 'compose' ? (
            <Compose
              {...shared}
              {...modal}
              model={prefs.model}
              queued={setQueued}
              sendPending={!!queued}
              close={close}
            />
          ) : (
            <Edit m={current} patch={patch} snooze={modal === 'snooze'} close={close} />
          )}
          {note}
        </Modal>
      ) : (
        note
      )}
    </div>
  )
}

function Briefing({ account, emails, go, open, now, request, prefs, notify, demo }) {
  const tasks = emails
    .filter((m) => visible(m, 'Today', now))
    .sort(
      (a, b) =>
        (Date.parse(a.due_at || a.follow_up_at) || Infinity) -
        (Date.parse(b.due_at || b.follow_up_at) || Infinity),
    )
  const h = new Date().getHours()
  return (
    <section className="brief">
      <div className="cover">
        <div className="eyebrow">
          {new Date().toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' })}
        </div>
        <h2>
          Good {h < 12 ? 'morning' : h < 18 ? 'afternoon' : 'evening'}
          {account.name ? ', ' + account.name.split(' ')[0] : ''}
        </h2>
        <p>{tasks.length ? tasks.length + ' to review today' : 'No pending items'}</p>
      </div>
      <div className="row">
        <h3>Today's briefing</h3>
        <button onClick={() => go('Today')}>
          View all <ArrowUpRight />
        </button>
      </div>
      {!demo && !!tasks.length && <Summary {...{ request, prefs, notify, emails, open }} />}
      {tasks.slice(0, 6).map((m) => (
        <button key={m.id} className="highlight" onClick={() => open(m)}>
          <Avatar name={m.sender} />
          <span>
            <strong>{m.task || m.subject}</strong>
            <small>
              {m.follow_up_at ? 'Follow up · ' : ''}
              {m.sender} · {fmt(m.due_at || m.follow_up_at || m.received_at)}
            </small>
          </span>
          <ChevronRight />
        </button>
      ))}
      {!tasks.length && <p>Open a message to review it, set a deadline or draft a reply.</p>}
    </section>
  )
}
