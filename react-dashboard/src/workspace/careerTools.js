const clean = (s) => (typeof s === 'string' ? s.trim().replace(/\s+/g, ' ') : '')
const norm = (s) => clean(s).toLowerCase()
const timestamp = (m) => Date.parse(m.received_at) || 0

// Merge by exact company + role, never just by company when there are multiple roles.
export function applications(emails, postings = []) {
  const groups = new Map()
  const history = emails.filter((m) => m.job?.company).sort((a, b) => timestamp(b) - timestamp(a))
  for (const event of [...history, ...postings]) {
    const { company, role = '', stage } = event.job
    const id = JSON.stringify([norm(company), norm(role)])
    const group = groups.get(id) || { id, company, role, stage, messages: [] }
    if (event.saved) group.posting = event
    else group.messages.push(event)
    groups.set(id, group)
  }
  return [...groups.values()]
}

// Parse UTF-8 comma-delimited files including quoted descriptions and doubled quotes.
function csv(text) {
  const rows = []
  let row = [],
    quoted = false,
    token = ''
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (c === '"' && quoted && text[i + 1] === '"') {
      token += c
      i++
    } else if (c === '"') quoted = !quoted
    else if (!quoted && (c === ',' || c === '\n')) {
      row.push(token.trim())
      token = ''
      if (c === '\n') {
        if (row.some(Boolean)) rows.push(row)
        row = []
      }
    } else token += c
  }
  if (quoted) throw Error('Close the quoted fields in your CSV.')
  if (token || row.length) rows.push([...row, token.trim()])
  const [header = [], ...data] = rows
  return data.map((r) => Object.fromEntries(header.map((key, i) => [norm(key), r[i]])))
}

export function parsePostings(text) {
  const data = /^[\[{]/.test(text.trim()) ? JSON.parse(text) : csv(text)
  const rows = Array.isArray(data) ? data : data?.items
  if (!Array.isArray(rows) || !rows.length || rows.length > 500)
    throw Error('Choose a file with 1–500 listings.')
  return rows.map((r, i) => {
    const company = clean(r?.company)
    const role = clean(r?.title || r?.job_title || r?.role)
    if (!company || !role) throw Error('Listing ' + (i + 1) + ' needs company and title columns.')
    return {
      saved: true,
      job: { company, role, stage: 'Saved' },
      body: clean(r.description).slice(0, 10000),
      location: clean(r.location),
    }
  })
}

export const context = (m) =>
  [m?.body || m?.body_preview || m?.snippet, ...(m?.attachments || []).map((a) => a.snippet)]
    .filter(Boolean)
    .join('\n')

const skillWords = new Set(
  (
    'python javascript typescript c++ c# java golang kotlin sql node.js react reactjs vue django flutter swift ' +
    'spring docker kubernetes git linux aws azure pytorch tensorflow pandas excel analytics tableau statistics ' +
    'research writing figma design portfolio prototyping prototype sketches branding illustration marketing ' +
    'strategy campaigns sales communication leadership teamwork collaboration negotiation documentation'
  ).split(' '),
)
const tokenize = (s) => norm(s).match(/[\p{L}\d]+(?:[.#][\p{L}\d]+|\+\+|#)?/gu) || []
export function keywords(group) {
  const text = [group.posting?.body, ...group.messages.slice(0, 5).map(context)].join(' ')
  return [...new Set([...tokenize(group.role), ...tokenize(text).filter((t) => skillWords.has(t))])]
    .filter((t) => !['and', 'the', 'for', 'of', 'at', 'with'].includes(t))
    .slice(0, 20)
}

export function matches(terms, text) {
  const words = new Set(tokenize(text))
  return terms.filter((term) => words.has(term))
}

// Show original phrases. Do not assume annual salary or convert amounts across currencies.
export function excerpt(text, pattern) {
  const sentence = text.split(/\n|(?<=[.!?])\s+/).find((line) => pattern.test(line))
  if (!sentence) return ''
  const at = Math.max(0, sentence.search(pattern) - 55)
  return (at ? '…' : '') + sentence.slice(at, at + 175).trim() + (sentence.length > at + 175 ? '…' : '')
}
