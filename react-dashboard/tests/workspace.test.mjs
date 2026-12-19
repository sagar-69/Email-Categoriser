import test from 'node:test'
import assert from 'node:assert/strict'
import { examples, visible } from '../src/workspace/data.js'
import { summarize, csv } from '../src/workspace/insightData.mjs'
import { applications, parsePostings } from '../src/workspace/careerTools.js'

test('reading mail does not remove a task; snoozing or closing it does', () => {
  const m = { ...examples()[0], is_read: 1 }
  assert.ok(visible(m, 'Tasks'))
  assert.ok(visible(m, 'Today'))
  assert.ok(!visible({ ...m, done: true }, 'Tasks'))
  assert.ok(!visible({ ...m, snooze_until: '2030-01-01' }, 'Today', Date.parse('2029-12-31')))
  assert.ok(visible({ ...m, snooze_until: '2030-01-01' }, 'Today', Date.parse('2030-01-02')))
})
test('waiting times pair messages by thread and use the last inbound message', () => {
  const msg = (time, is_sent, thread_id = 'one') => ({
    thread_id,
    is_sent,
    received_at: '2026-04-01T' + time + ':00Z',
  })
  const data = summarize(
    [msg('09:00', 0), msg('09:10', 0), msg('09:11', 1, 'two'), msg('09:40', 1)],
    7,
    new Date('2026-04-01T10:00Z'),
  )
  assert.equal(data.average, '30m')
  assert.equal(data.replies, 1)
  assert.equal(data.inbox.length, 2)
  assert.equal(data.sent, 2)
})
test('CSV export treats untrusted subjects as text', () => {
  assert.ok(csv([{ subject: '  =SUM(A1:A5)' }]).includes("'  =SUM(A1:A5)"))
})
test('application history keeps separate roles and groups exact posting matches', () => {
  const mail = examples()[0]
  const saved = parsePostings(
    'company,title,description\nStudio North,Product Designer,"UX, research"\nStudio North,Engineer,Python',
  )
  const jobs = applications([mail], saved)
  assert.equal(jobs.length, 2)
  assert.equal(jobs[0].posting.body, 'UX, research')
  assert.equal(jobs[0].stage, 'Interview')
  assert.throws(() => parsePostings('company,garbage\nExample,foo'))
})
test('resolved threads do not generate stale follow-ups or actions', () => {
  const message = { latest_in_thread: false, action_label: 'ACTION_REQUIRED', follow_up_at: '2025-05-02' }
  for (const view of ['Today', 'Tasks', 'Follow-ups']) assert.ok(!visible(message, view))
})
