import React, { useState } from 'react'
import {
  Star,
  ArrowLeft,
  Clock,
  Check,
  CalendarPlus,
  Reply,
  SlidersHorizontal,
  ExternalLink,
  Sparkles,
  TriangleAlert,
  Forward,
  Undo2,
  Paperclip,
} from 'lucide-react'
import { fmt, title, dateAt, desktop } from './data'

export const initials = (s) =>
  (s || '?')
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0])
    .join('')
    .toUpperCase()
export function Avatar({ name }) {
  return (
    <span aria-hidden="true" className={'avatar hue' + ((name || 'a').charCodeAt(0) % 5)}>
      {initials(name)}
    </span>
  )
}
export function Button({ icon: Icon, label, ...props }) {
  return (
    <button className="icon" aria-label={label} title={label} {...props}>
      <Icon size={18} />
    </button>
  )
}

const fields = {
  action_label: ['ACTION_REQUIRED', 'AWAITING_REPLY', 'FYI', 'REFERENCE'],
  priority_label: ['URGENT', 'STANDARD', 'LOW_PRIORITY'],
  dept_label: ['HR_ADMIN', 'INTERNAL_PROJECT', 'EXTERNAL_CLIENT', 'IT_SYSTEMS', 'FINANCE'],
  email_type_label: ['SALES', 'SUPPORT', 'SPAM', 'MARKETING', 'GENERAL', 'INTERNAL'],
}
const times = {
  due_at: 'Deadline',
  reminder_at: 'Remind me',
  follow_up_at: 'Follow up',
  snooze_until: 'Snooze until',
}
const localTime = (v) =>
  v
    ? new Date(new Date(v).getTime() - new Date(v).getTimezoneOffset() * 60000).toISOString().slice(0, 16)
    : ''
export function Edit({ m, patch, close, snooze }) {
  const [job, setJob] = useState(!!m.job)
  const [saving, setSaving] = useState(false)
  async function save(e) {
    e.preventDefault()
    const values = Object.fromEntries(new FormData(e.target))
    const changes = {}
    for (const k of Object.keys(times)) {
      if (values[k] !== localTime(m[k])) changes[k] = values[k] ? new Date(values[k]).toISOString() : null
    }
    if (!snooze) {
      if (values.task !== (m.task || '')) changes.task = values.task.trim() || null
      if (job) changes.job = { company: values.company, role: values.role, stage: values.stage }
      else if (m.job) changes.job = null
      for (const k of Object.keys(fields))
        if (values[k] && (values[k] !== m[k] || values.learn)) changes[k] = values[k]
      if (values.learn) changes.learn_sender = true
      if (m.needs_review && values.action_label && values.priority_label) changes.needs_review = false
    }
    setSaving(true)
    if (!Object.keys(changes).length || (await patch(m, changes))) close()
    setSaving(false)
  }
  return (
    <form onSubmit={save} className="stack">
      <h2>{snooze ? 'Snooze message' : 'Organise message'}</h2>
      {!snooze && (
        <label>
          Task
          <input name="task" defaultValue={m.task} placeholder="What needs to happen?" />
        </label>
      )}
      <div className="pair">
        {Object.entries(times)
          .filter(([k]) => !snooze || k === 'snooze_until')
          .map(([k, v]) => (
            <label key={k}>
              {v}
              <input
                type="datetime-local"
                name={k}
                defaultValue={localTime(m[k] || (snooze ? dateAt(1, 9) : null))}
              />
            </label>
          ))}
      </div>
      {!snooze && (
        <>
          <div className="pair">
            {Object.entries(fields).map(([k, list]) => (
              <label key={k}>
                {title(k.replace('_label', ''))}
                <select name={k} defaultValue={m[k] || ''}>
                  <option value="">Unclassified</option>
                  {list.map((t) => (
                    <option key={t} value={t}>
                      {title(t)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {!m.is_sent && (
            <label>
              <input type="checkbox" name="learn" /> Use selected labels for this sender in future
            </label>
          )}
          <label>
            <input type="checkbox" checked={job} onChange={(e) => setJob(e.target.checked)} /> Track as a
            job application
          </label>
          {job && (
            <>
              <label>
                Company
                <input name="company" required defaultValue={m.job?.company} />
              </label>
              <div className="pair">
                <label>
                  Role
                  <input name="role" defaultValue={m.job?.role} />
                </label>
                <label>
                  Stage
                  <select name="stage" defaultValue={m.job?.stage}>
                    {[
                      'Applied',
                      'Shortlisted',
                      'Assessment',
                      'Interview',
                      'Offer',
                      'Rejected',
                      'Withdrawn',
                    ].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                </label>
              </div>
            </>
          )}
        </>
      )}
      <button disabled={saving} className="primary">
        {snooze ? 'Snooze' : 'Save changes'}
      </button>
    </form>
  )
}

export function Compose({ m, forward, request, close, notify, demo, model, queued, sendPending }) {
  const reply = m && !forward && !m.is_sent
  const [text, setText] = useState(
    forward ? '\n\n---------- Forwarded message ----------\n' + (m.body || m.snippet) : '',
  )
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  async function generate() {
    setBusy(true)
    try {
      const instruction = document.getElementById('tone').value
      const result = demo
        ? {
            draft:
              'Hi ' +
              m.sender.split(' ')[0] +
              ',\n\nThank you for the update. I’ll review the details and get back to you shortly.\n\nBest,\nSagar',
          }
        : await request(
            'emails/' +
              m.id +
              '/generate-reply' +
              (model ? '?model_name=' + encodeURIComponent(model) : ''),
            { instruction },
          )
      setText(result.draft)
      setDraft(result.draft)
    } catch (e) {
      notify(e.message)
    } finally {
      setBusy(false)
    }
  }
  async function submit(e) {
    e.preventDefault()
    const { to, subject } = Object.fromEntries(new FormData(e.target))
    const sending = e.nativeEvent.submitter?.value === 'send'
    if (sending && !window.confirm('Send this reply to ' + to + '? You will have 8 seconds to undo.'))
      return
    setBusy(true)
    try {
      if (demo) notify('Demo only. No Gmail changes were made.')
      else if (sending)
        queued(await request('emails/' + m.id + '/queue-send', { text, original_draft: draft }))
      else {
        await request('drafts', { to, subject, body: text })
        notify('Saved to Gmail drafts')
      }
      close()
    } catch (e) {
      notify(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className="stack" onSubmit={submit}>
      <h2>{reply ? 'Reply' : forward ? 'Forward' : m ? 'Follow up' : 'New message'}</h2>
      <label>
        To
        <input
          type="email"
          name="to"
          required
          readOnly={!!reply}
          defaultValue={
            forward ? '' : m?.is_sent ? m.recipient?.match(/[^\s<,]+@[^\s>,]+/)?.[0] : m?.sender_email
          }
        />
      </label>
      <label>
        Subject
        <input
          name="subject"
          defaultValue={m ? (forward ? 'Fwd: ' : /^re:/i.test(m.subject) ? '' : 'Re: ') + m.subject : ''}
          readOnly={!!reply}
        />
      </label>
      {reply && (
        <div className="row">
          <input
            id="tone"
            placeholder="Optional instructions for local AI"
            aria-label="Draft instructions"
          />
          <button type="button" disabled={busy} onClick={generate}>
            <Sparkles />
            {demo ? 'Sample reply' : 'Draft reply'}
          </button>
        </div>
      )}
      <textarea
        aria-label="Message"
        placeholder="Write your message…"
        required
        rows="8"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="row">
        <button className="primary" disabled={busy || !text.trim()}>
          {demo ? 'Try saving a draft' : 'Save Gmail draft'}
        </button>
        {reply && !demo && (
          <button disabled={busy || sendPending || !text.trim()} value="send">
            Send reply
          </button>
        )}
      </div>
    </form>
  )
}

export function Reader({ m, patch, request, notify, demo, back, show, compose, thread, open, prefs }) {
  async function calendar(google) {
    if (demo) {
      notify('Calendar export is available for connected mailboxes.')
      return
    }
    try {
      const result = await request(
        'workspace/emails/' + m.id + '/calendar' + (google ? '?format=google' : ''),
      )
      const a = document.createElement('a')
      a.href = google ? result.url : URL.createObjectURL(result)
      if (!google) a.download = 'inbox-reminder.ics'
      else if (!desktop) {
        a.target = '_blank'
        a.rel = 'noopener noreferrer'
      }
      document.body.appendChild(a)
      a.click()
      a.remove()
      if (!google) setTimeout(() => URL.revokeObjectURL(a.href), 5000)
    } catch (e) {
      notify(e.message)
    }
  }
  const who = m.is_sent ? 'Me' : m.sender || m.sender_email
  return (
    <article className="reader">
      <div className="actions">
        <Button label="Back to list" icon={ArrowLeft} onClick={back} />
        <Button
          label={m.starred ? 'Remove star' : 'Star message'}
          icon={Star}
          data-star={!!m.starred}
          onClick={() => patch(m, { starred: !m.starred })}
        />
        <Button
          label={Date.parse(m.snooze_until) > Date.now() ? 'Clear snooze' : 'Snooze'}
          icon={Clock}
          onClick={() =>
            Date.parse(m.snooze_until) > Date.now() ? patch(m, { snooze_until: null }) : show('snooze')
          }
        />
        <Button label="Organise message" icon={SlidersHorizontal} onClick={() => show('edit')} />
        <button className="done" onClick={() => patch(m, { done: !m.done, snooze_until: null })}>
          {m.done ? <Undo2 /> : <Check />}
          {m.done ? 'Reopen' : 'Mark done'}
        </button>
      </div>
      <div className="letter">
        <div className="eyebrow">
          {m.is_sent
            ? 'Sent'
            : m.hr_category && m.hr_category !== 'NON_HR'
              ? title(m.hr_category)
              : title(m.email_type_label) || 'Inbox'}{' '}
          {m.priority_label === 'URGENT' && <em>Urgent</em>}
        </div>
        <h2>{m.subject}</h2>
        <div className="sender">
          <Avatar name={who} />
          <div>
            <strong>{who}</strong>
            <small>{m.is_sent ? 'To ' + (m.recipient || 'recipient') : m.sender_email}</small>
          </div>
          <small>{fmt(m.received_at)}</small>
        </div>
        {m.warnings?.map((w) => (
          <p key={w} className="danger">
            <TriangleAlert /> {w}
          </p>
        ))}
        {(m.task ||
          m.reason ||
          m.hr_reasoning ||
          m.follow_up_at ||
          m.needs_review ||
          m.reminder_at ||
          m.due_at) && (
          <aside>
            <div className="row">
              <Sparkles />
              <strong>
                {m.needs_review ? 'Review suggested' : m.task ? 'Next step' : 'Inbox insight'}
              </strong>
              <button onClick={() => show('edit')}>Edit</button>
            </div>
            <p>
              {m.task ||
                m.hr_reasoning ||
                m.reason ||
                (m.follow_up_at
                  ? 'Check whether a reply has arrived.'
                  : 'Check labels and dates before acting.')}
            </p>
            {Object.entries(times).map(([k, v]) =>
              m[k] ? (
                <small key={k}>
                  {v} · {fmt(m[k])}
                </small>
              ) : null,
            )}
            {(m.due_at || m.follow_up_at) && (
              <div className="row">
                <button onClick={() => calendar(false)}>
                  <CalendarPlus />
                  Export .ics
                </button>
                <button onClick={() => calendar(true)}>
                  Google Calendar
                  <ExternalLink />
                </button>
              </div>
            )}
          </aside>
        )}
        {!demo && <Summary {...{ m, request, prefs, notify }} />}
        <div className="body">
          {m.body || m.body_preview || m.snippet || 'No text preview available.'}
        </div>
        {m.attachments?.map((a, i) => (
          <details key={i}>
            <summary>
              <Paperclip />
              {a.filename} {a.duplicate ? '· Duplicate' : ''}
            </summary>
            <p>{a.snippet || title(a.status)}</p>
          </details>
        ))}
        {thread.length > 0 && (
          <details>
            <summary>Other messages in thread ({thread.length})</summary>
            {thread.map((t) => (
              <button key={t.id} onClick={() => open(t)}>
                {t.sender} · {fmt(t.received_at)}
              </button>
            ))}
          </details>
        )}
        {m.unsubscribe_url && (
          <a
            href={m.unsubscribe_url}
            rel="noreferrer"
            target={desktop ? '_self' : '_blank'}
            onClick={(e) => {
              if (!confirm('Visit this sender’s unsubscribe page?\n' + m.unsubscribe_url))
                e.preventDefault()
            }}
          >
            Unsubscribe on sender’s website ↗
          </a>
        )}
        <div className="row footer">
          <button className="primary" onClick={() => compose(m)}>
            <Reply />
            {m.is_sent ? 'Follow up' : 'Reply'}
          </button>
          <button onClick={() => compose(m, true)}>
            <Forward />
            Forward
          </button>
          {!demo && (
            <a
              href={
                'https://mail.google.com/mail/?authuser=' +
                encodeURIComponent(m.owner_email) +
                '#all/' +
                encodeURIComponent(m.id)
              }
              target={desktop ? '_self' : '_blank'}
              rel="noreferrer"
            >
              Gmail <ExternalLink />
            </a>
          )}
        </div>
      </div>
    </article>
  )
}

export function Summary({ m, request, prefs, notify, emails, open }) {
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  async function generate() {
    setBusy(true)
    try {
      setResult(await request('summary', { model: prefs.model, email_id: m?.id }))
    } catch (e) {
      notify(e.message)
    } finally {
      setBusy(false)
    }
  }
  if (result)
    return (
      <aside>
        <strong>Local AI summary</strong>
        <p>{result.answer}</p>
        {!m &&
          result.ids.map((id, i) => {
            const msg = emails.find((x) => x.id === id)
            return (
              msg && (
                <button key={id} onClick={() => open(msg)}>
                  [{i + 1}] {msg.subject}
                </button>
              )
            )
          })}
      </aside>
    )
  return (
    <button className="summarize" onClick={generate} disabled={busy}>
      <Sparkles />
      {busy ? 'Summarising…' : m ? 'Summarise' : 'Summarise my day'}
    </button>
  )
}
