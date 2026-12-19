import React, { useMemo, useRef, useState } from 'react'
import {
  ArrowUpRight,
  BriefcaseBusiness,
  Check,
  ClipboardList,
  FileText,
  Inbox,
  Mail,
  Scale,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { applications, context, excerpt, keywords, matches, parsePostings } from './careerTools'
import './career.css'

const date = (d) =>
  Number.isFinite(Date.parse(d))
    ? new Date(d).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
    : ''
const stages = [
  'Applied',
  'Shortlisted',
  'Assessment',
  'Interview',
  'Offer',
  'Rejected',
  'Withdrawn',
  'Saved',
]
const initial = (name) => name.trim().slice(0, 1).toUpperCase()

function Offers({ groups, open }) {
  return (
    <div className="career-offers">
      {groups.map((g) => {
        const source = g.messages[0]
        const text = context(source)
        const pay = excerpt(text, /salary|stipend|compensation|\bctc\b|\blpa\b|\binr\b|[₹$£€]/i)
        const location = excerpt(text, /remote|hybrid|office|location|based in|relocat/i)
        const start = excerpt(text, /start date|start on|joining|commenc/i)
        return (
          <article key={g.id}>
            <h3>{g.company}</h3>
            <p>{g.role || 'Role unspecified'}</p>
            <dl>
              {[
                ['Compensation', pay],
                ['Workplace', location],
                ['Start', start],
                ['Respond by', date(source.due_at)],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value || 'Check offer letter'}</dd>
                </div>
              ))}
            </dl>
            <button onClick={() => open(source)}>
              Review email <ArrowUpRight size={15} />
            </button>
          </article>
        )
      })}
    </div>
  )
}

function Resume({ group, versions, setVersions }) {
  const [resume, setResume] = useState('')
  const [name, setName] = useState('')
  const terms = keywords(group)
  const candidates = resume.trim()
    ? [...versions, { name: name.trim() || 'Draft', text: resume, draft: true }]
    : versions
  function add(e) {
    e.preventDefault()
    if (!resume.trim() || !name.trim() || versions.length >= 8) return
    setVersions([...versions, { name: name.trim(), text: resume }])
    setName('')
    setResume('')
  }
  return (
    <div className="career-tools">
      <h4>Compare résumé versions</h4>
      <p>
        Checks exact words from this role and its messages. Text stays in this view and clears when you
        leave Applications.
      </p>
      <form onSubmit={add}>
        <input
          aria-label="Résumé version"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Version name"
          maxLength={60}
        />
        <textarea
          aria-label="Résumé text"
          placeholder="Paste résumé text"
          value={resume}
          onChange={(e) => setResume(e.target.value)}
          maxLength={40000}
        />
        <button disabled={!resume.trim() || !name.trim() || versions.length >= 8}>
          Keep version ({versions.length}/8)
        </button>
      </form>
      {!terms.length && <p>No role keywords found in these messages.</p>}
      {candidates.map(({ name, text, draft }, i) => {
        const matched = matches(terms, text)
        return (
          <div className="career-version" key={i}>
            <div className="career-row">
              <strong>{name}</strong>
              {terms.length > 0 && (
                <small>
                  {matched.length} / {terms.length} terms
                </small>
              )}
              {!draft && (
                <button
                  aria-label={'Remove ' + name}
                  onClick={() => setVersions(versions.filter((_, n) => i !== n))}
                >
                  <Trash2 size={15} />
                </button>
              )}
            </div>
            {terms.map((t) => (
              <span key={t} className={matched.includes(t) ? 'career-match' : ''}>
                {matched.includes(t) && <Check size={12} />} {t}
              </span>
            ))}
          </div>
        )
      })}
    </div>
  )
}

function Detail({ group, open, versions, setVersions }) {
  const [tab, setTab] = useState('History')
  const latest = group.messages[0]
  const note = excerpt(
    context(latest || group.posting),
    /interview|assessment|prepare|bring |portfolio|discuss|present |project|coding/i,
  )
  const focus = keywords(group).slice(-3).join(', ')
  return (
    <article className="career-detail">
      <div className="career-row">
        <div>
          <h3>{group.company}</h3>
          <p>{group.role || 'Role unspecified'}</p>
        </div>
        {latest && (
          <button className="career-primary" onClick={() => open(latest)}>
            <Mail size={15} /> Open email
          </button>
        )}
      </div>
      {latest?.task && !latest.done && (
        <div className="career-next">
          <ClipboardList size={18} />
          <div>
            <strong>{latest.task}</strong>
            {latest.due_at && <p>Due {date(latest.due_at)}</p>}
          </div>
        </div>
      )}
      <div className="career-tabs">
        {['History', 'Interview prep', 'Résumé'].map((name) => (
          <button key={name} onClick={() => setTab(name)} aria-pressed={tab === name}>
            {name}
          </button>
        ))}
      </div>
      {tab === 'History' && (
        <>
          {group.messages.map((m) => (
            <button className="career-event" onClick={() => open(m)} key={m.id}>
              <span>
                <strong>{m.job.stage}</strong> <small>{date(m.received_at)}</small>
                <p>{m.subject || 'Open original message'}</p>
              </span>
              <ArrowUpRight size={16} />
            </button>
          ))}
          {group.posting && (
            <div className="career-posting">
              <h4>Imported listing</h4>
              <p>{group.posting.location}</p>
              <p>{group.posting.body || 'No description included.'}</p>
            </div>
          )}
        </>
      )}
      {tab === 'Interview prep' && (
        <div className="career-tools">
          <h4>Practice for {group.company}</h4>
          {note && <blockquote>{note}</blockquote>}
          <ol>
            <li>
              Why did you choose {group.role || 'this role'} at {group.company}?
            </li>
            <li>
              Which project shows your experience{focus ? ' with ' + focus : ''}? Describe one decision
              and its result.
            </li>
            <li>What would you ask the team about your first month?</li>
          </ol>
          {latest && (
            <button onClick={() => open(latest)}>
              Check instructions <ArrowUpRight size={15} />
            </button>
          )}
        </div>
      )}
      {tab === 'Résumé' && <Resume group={group} versions={versions} setVersions={setVersions} />}
    </article>
  )
}

function Tracker({ emails, open }) {
  const [filter, setFilter] = useState('All')
  const [selected, setSelected] = useState(null)
  const [postings, setPostings] = useState([])
  const [versions, setVersions] = useState([])
  const [error, setError] = useState('')
  const [compare, setCompare] = useState(false)
  const chooser = useRef()
  const groups = useMemo(() => applications(emails, postings), [emails, postings])
  const offers = groups.filter((g) => g.stage === 'Offer')
  const counts = new Map([['All', groups.length]])
  for (const stage of stages) {
    const n = groups.filter((g) => g.stage === stage).length
    if (n) counts.set(stage, n)
  }
  const active = counts.has(filter) ? filter : 'All'
  const visible = groups.filter((g) => active === 'All' || g.stage === active)
  const current = visible.find((g) => g.id === selected) || visible[0]
  const comparing = compare && offers.length > 0
  async function importFile(e) {
    const file = e.target.files[0]
    if (!file) return
    e.target.value = ''
    try {
      if (file.size > 1024 * 1024) throw Error('Choose a file under 1 MB.')
      setPostings(parsePostings(await file.text()))
      setCompare(false)
      setFilter('All')
      setError('')
    } catch (err) {
      setError(err instanceof SyntaxError ? 'Check the format of the JSON file.' : err.message)
    }
  }
  return (
    <section className="career">
      <div className="career-row">
        <div className="career-title">
          <BriefcaseBusiness size={21} />
          <h3>Application tracker</h3>
        </div>
        <div className="career-actions">
          {offers.length > 0 && (
            <button aria-pressed={comparing} onClick={() => setCompare(!comparing)}>
              <Scale size={16} />
              {comparing ? 'Back to tracker' : 'Compare offers'}
            </button>
          )}
          <button onClick={() => chooser.current.click()}>
            <Upload size={15} />
            {postings.length ? 'Replace listings' : 'Import listings'}
          </button>
          <input hidden type="file" ref={chooser} accept=".csv,.json" onChange={importFile} />
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      {postings.length > 0 ? (
        <div className="career-row">
          <small>{postings.length} listings imported for this view only.</small>
          <button onClick={() => setPostings([])}>
            <X size={14} /> Clear listings
          </button>
        </div>
      ) : (
        <p>
          Import Internship Radar JSON or a CSV with company, title and description. Listings stay in this
          view only.
        </p>
      )}
      {comparing ? (
        <Offers groups={offers} open={open} />
      ) : (
        <>
          <div className="career-tabs">
            {[...counts].map(([stage, count]) => (
              <button key={stage} onClick={() => setFilter(stage)} aria-pressed={active === stage}>
                {stage} · {count}
              </button>
            ))}
          </div>
          {!current ? (
            <div className="career-empty">
              <Inbox size={34} />
              <h3>No applications yet</h3>
              <p>
                Application confirmations, interviews and offers appear here after you sync your email.
              </p>
            </div>
          ) : (
            <div className="career-grid">
              <div className="career-list">
                {visible.map((g) => (
                  <button key={g.id} onClick={() => setSelected(g.id)} aria-pressed={current.id === g.id}>
                    <span className="career-avatar">{initial(g.company)}</span>
                    <span>
                      <strong>{g.company}</strong>
                      <p>{g.role || 'Role unspecified'}</p>
                      <small>
                        {g.stage}
                        {g.messages.length > 1 && ' · ' + g.messages.length + ' emails'}
                      </small>
                    </span>
                  </button>
                ))}
              </div>
              <Detail
                key={current.id}
                group={current}
                open={open}
                versions={versions}
                setVersions={setVersions}
              />
            </div>
          )}
        </>
      )}
    </section>
  )
}

export default function Career({ emails, open }) {
  return <Tracker key={emails[0]?.owner_email || 'preview'} emails={emails} open={open} />
}
