export const dimensions = {
  action_label: 'Action',
  priority_label: 'Priority',
  email_type_label: 'Email type',
  dept_label: 'Department',
  hr_category: 'HR',
  'job.stage': 'Applications',
}

export const label = (value) =>
  value === 'FYI'
    ? value
    : value
        .replaceAll('_', ' ')
        .toLowerCase()
        .replace(/^./, (ch) => ch.toUpperCase())

export function groups(inbox, field) {
  const map = new Map()
  for (const m of inbox) {
    if (field === 'job.stage' && !m.job) continue
    if (field === 'hr_category' && (!m.hr_category || m.hr_category === 'NON_HR')) continue
    const key = (field === 'job.stage' ? m.job.stage : m[field]) || 'Unclassified'
    if (!map.has(key)) map.set(key, [])
    map.get(key).push(m)
  }
  return Array.from(map.entries()).sort((a, b) => b[1].length - a[1].length)
}

export function summarize(all, days, now = new Date()) {
  const daily = new Map()
  for (let i = days - 1; i >= 0; i--) {
    const when = new Date(now)
    when.setDate(now.getDate() - i)
    daily.set(when.toDateString(), {
      day: when.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
      received: 0,
      sent: 0,
    })
  }
  const inbox = [],
    replies = [],
    waiting = new Map()
  let sent = 0
  for (const m of [...all].sort((a, b) => Date.parse(a.received_at) - Date.parse(b.received_at))) {
    const stamp = new Date(m.received_at)
    const day = daily.get(stamp.toDateString())
    if (!day || stamp > now) continue
    if (m.is_sent) {
      day.sent++
      sent++
      // Pair a sent message with only the most recent unanswered inbound.
      if (waiting.has(m.thread_id)) {
        replies.push(stamp - waiting.get(m.thread_id))
        waiting.delete(m.thread_id)
      }
    } else {
      day.received++
      inbox.push(m)
      if (m.thread_id) waiting.set(m.thread_id, stamp)
    }
  }
  const reviewed = inbox.filter((m) => m.reviewed)
  const actionable = inbox.filter(
    (m) =>
      !m.done &&
      !(Date.parse(m.snooze_until) > now) &&
      (m.task || (m.latest_in_thread !== false && m.action_label === 'ACTION_REQUIRED')),
  )
  const minutes = Math.round(replies.reduce((s, v) => s + v, 0) / Math.max(1, replies.length) / 60000)
  return {
    inbox: inbox.reverse(),
    daily: Array.from(daily.values()),
    sent,
    actionable: actionable.length,
    reviewed: reviewed.length,
    corrections: reviewed.filter((m) => m.corrected).length,
    average:
      replies.length === 0
        ? '—'
        : minutes < 60
          ? minutes + 'm'
          : minutes < 1440
            ? (minutes / 60).toFixed(1) + 'h'
            : (minutes / 1440).toFixed(1) + 'd',
    replies: replies.length,
  }
}

function cell(input) {
  // Treat untrusted mail fields as plain text when opened in a spreadsheet.
  let value = String(input ?? '').replace(/[\r\n\t]+/g, ' ')
  if (/^\s*[=+@-]/.test(value)) value = "'" + value
  return '"' + value.replaceAll('"', '""') + '"'
}

export function csv(inbox) {
  const fields = [
    'received_at',
    'sender_email',
    'subject',
    'action_label',
    'priority_label',
    'dept_label',
    'email_type_label',
    'hr_category',
    'due_at',
    'done',
  ]
  return [fields, ...inbox.map((m) => fields.map((f) => m[f]))]
    .map((row) => row.map(cell).join(','))
    .join('\r\n')
}
