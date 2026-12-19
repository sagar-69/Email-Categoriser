export const demoAccount = { email: 'preview@example.test', name: 'Sagar Raghav', demo: true }
export const dateAt = (days = 0, hour = 17) => {
  const d = new Date()
  d.setDate(d.getDate() + days)
  d.setHours(hour, 0, 0, 0)
  return d.toISOString()
}
export const examples = () =>
  [
    [
      'Aisha Mehta',
      'Interview invitation · Product Designer',
      'Please confirm by 5 PM today whether Tuesday at 11 AM works for your design interview. We’ll talk through a project of your choice and leave time for questions.\n\nYou’re welcome to bring sketches or a prototype. Looking forward to meeting you!',
      {
        task: 'Confirm the interview time',
        due_at: dateAt(),
        priority_label: 'URGENT',
        job: { company: 'Studio North', role: 'Product Designer', stage: 'Interview' },
        hr_category: 'INTERVIEW',
        starred: true,
        reason: 'Aisha needs your confirmation by 5 PM today.',
        sender_email: 'aisha@studionorth.example',
      },
    ],
    [
      'Rohan Kapoor',
      'A few thoughts on the new layouts',
      'Could you share the updated tablet layout before our review tomorrow? The smaller navigation looks good.',
      { task: 'Share the updated tablet layout', due_at: dateAt(1, 10) },
    ],
    [
      'Design Weekly',
      'Issue 84 · The art of doing less',
      'This week we look at how five design teams make their tools simpler to use.',
      { email_type_label: 'MARKETING' },
    ],
    [
      'Nina Roy',
      'September invoice',
      'Here is the updated statement for your records.',
      {
        dept_label: 'FINANCE',
        attachments: [{ filename: 'Statement.pdf', snippet: 'September · Paid', status: 'indexed' }],
        is_read: 1,
      },
    ],
    [
      'Placement Office',
      'Upload your portfolio',
      'Please send us your portfolio by Friday to finish your application.',
      {
        task: 'Upload portfolio',
        due_at: dateAt(3),
        job: { company: 'Willow', role: 'Design intern', stage: 'Applied' },
        is_read: 1,
      },
    ],
    [
      'Dev Shah',
      'Re: Research notes',
      'Thanks, I’ll collect the feedback this week and reply with next steps.',
      { action_label: 'AWAITING_REPLY', follow_up_at: dateAt(-1), is_read: 1 },
    ],
    [
      'Studio Team',
      'Our first release is live',
      'We shipped the new release today. Thanks everyone!',
      { is_read: 1, starred: true },
    ],
    [
      'Campus Library',
      'Your reservation is ready',
      'You can collect your book at the front desk.',
      { is_read: 1 },
    ],
  ].map(([sender, subject, text, extra], i) => ({
    id: 'sample-' + i,
    sender,
    subject,
    sender_email: sender.split(' ')[0].toLowerCase() + '@example.test',
    received_at: new Date(Date.now() - [12, 48, 93, 130, 330, 1600, 2000, 3000][i] * 60000).toISOString(),
    body: 'Hi Sagar,\n\n' + text + '\n\nBest,\n' + sender,
    snippet: text,
    latest_in_thread: true,
    action_label: extra.task ? 'ACTION_REQUIRED' : 'FYI',
    email_type_label: 'GENERAL',
    dept_label: 'INTERNAL_PROJECT',
    priority_label: 'STANDARD',
    attachments: [],
    warnings: [],
    ...extra,
  }))
export function visible(m, view, now = Date.now()) {
  const asleep = Date.parse(m.snooze_until) > now
  const active = !m.done && !asleep
  switch (view) {
    case 'Inbox':
      return !m.is_sent && active
    case 'Today':
      return (
        active &&
        (m.task ||
          (m.latest_in_thread !== false &&
            (m.priority_label === 'URGENT' ||
              m.action_label === 'ACTION_REQUIRED' ||
              Date.parse(m.follow_up_at) <= now)))
      )
    case 'Tasks':
      return (
        active &&
        (m.task || (!m.is_sent && m.latest_in_thread !== false && m.action_label === 'ACTION_REQUIRED'))
      )
    case 'Follow-ups':
      return (
        active && m.latest_in_thread !== false && (m.follow_up_at || m.action_label === 'AWAITING_REPLY')
      )
    case 'Starred':
      return m.starred
    case 'Done':
      return m.done
    case 'Snoozed':
      return !m.done && asleep
    case 'Sent':
      return m.is_sent
    case 'Review':
      return active && (m.needs_review || m.warnings?.length)
    case 'HR':
      return m.hr_category && m.hr_category !== 'NON_HR'
    case 'Applications':
      return m.job
    case 'Calendar':
      return !m.done && (m.due_at || m.reminder_at || m.follow_up_at)
    case 'Files':
      return m.attachments?.length
    case 'Subscriptions':
      return m.unsubscribe_url || m.email_type_label === 'MARKETING'
    case 'Finance':
      return m.dept_label === 'FINANCE'
    default:
      return true
  }
}
export const fmt = (dt, opts = { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) =>
  dt && Number.isFinite(Date.parse(dt)) ? new Date(dt).toLocaleString('en-US', opts) : ''
export const title = (s) =>
  (s || '')
    .replaceAll('_', ' ')
    .toLowerCase()
    .replace(/^./, (l) => l.toUpperCase())
export const desktop = !!globalThis.__INBOX_DESKTOP__
const api = import.meta.env?.VITE_API_URL || ''
export async function call(url, token, body, method = body ? 'POST' : 'GET') {
  const r = await fetch(api + '/api/' + url, {
    method,
    headers: {
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail
    const error = new Error(
      typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Request failed (' + r.status + ')',
    )
    error.status = r.status
    throw error
  }
  return r.headers.get('content-type')?.includes('text/calendar') ? r.blob() : r.json()
}
