"""Account-scoped local search over synced messages and attachment extracts.

FTS5 is the default. Optional hybrid search progressively caches a bounded batch
of embeddings per request. No model call runs inside a SQLite write transaction.
"""
import re
import sqlite3
from array import array
from contextlib import closing, contextmanager

from data import store
from data.attachment_text import extract_files, preview
from pipeline import local_qa

_BATCH = 24
_NOISE = set("i my what which me can could find how who to the is are has have had in on at of for "
             "an a do does did from and or please show tell about with when where email emails".split())

_SCHEMA = """
CREATE TABLE IF NOT EXISTS mail_docs (
    doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    message_id TEXT NOT NULL,
    part INTEGER NOT NULL DEFAULT 0,
    filename TEXT DEFAULT '',
    size INTEGER,
    status TEXT,
    digest TEXT,
    subject TEXT DEFAULT '',
    sender TEXT DEFAULT '',
    labels TEXT DEFAULT '',
    body TEXT DEFAULT '',
    preview TEXT DEFAULT '',
    model TEXT,
    vector BLOB,
    UNIQUE(owner, message_id, part)
);
CREATE TRIGGER IF NOT EXISTS clear_email_docs AFTER DELETE ON emails BEGIN
    DELETE FROM mail_docs WHERE owner=OLD.owner_email AND message_id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS move_email_docs AFTER UPDATE OF owner_email,id ON emails
WHEN NEW.owner_email IS NOT OLD.owner_email OR NEW.id IS NOT OLD.id BEGIN
    DELETE FROM mail_docs WHERE owner=OLD.owner_email AND message_id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS invalidate_body AFTER UPDATE ON emails
WHEN NEW.subject IS NOT OLD.subject OR NEW.sender IS NOT OLD.sender
    OR NEW.sender_email IS NOT OLD.sender_email OR NEW.body IS NOT OLD.body
    OR NEW.body_preview IS NOT OLD.body_preview OR NEW.snippet IS NOT OLD.snippet
    OR NEW.action_label IS NOT OLD.action_label OR NEW.priority_label IS NOT OLD.priority_label
    OR NEW.dept_label IS NOT OLD.dept_label OR NEW.email_type_label IS NOT OLD.email_type_label
BEGIN
    DELETE FROM mail_docs WHERE owner=OLD.owner_email AND message_id=OLD.id AND part=0;
END;
CREATE VIRTUAL TABLE IF NOT EXISTS mail_fts USING fts5(
    filename, subject, sender, labels, body,
    content='mail_docs', content_rowid='doc_id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS add_doc AFTER INSERT ON mail_docs BEGIN
    INSERT INTO mail_fts(rowid, filename, subject, sender, labels, body)
    VALUES (NEW.doc_id, NEW.filename, NEW.subject, NEW.sender, NEW.labels, NEW.body);
END;
CREATE TRIGGER IF NOT EXISTS delete_doc AFTER DELETE ON mail_docs BEGIN
    INSERT INTO mail_fts(mail_fts, rowid, filename, subject, sender, labels, body)
    VALUES ('delete', OLD.doc_id, OLD.filename, OLD.subject, OLD.sender, OLD.labels, OLD.body);
END;
"""

_JOIN = """FROM mail_docs d JOIN emails e
           ON e.owner_email=d.owner AND e.id=d.message_id"""

_SELECT = f"""SELECT d.doc_id, e.id, e.subject, e.sender, e.received_at, d.filename, d.body
              {_JOIN}"""


@contextmanager
def _db(owner: str):
    if not owner or not owner.strip():
        raise ValueError("Mailbox owner is required")
    with closing(store._conn()) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='add_doc'").fetchone():
            con.executescript(_SCHEMA)
        with con:
            yield con


def _sync_bodies(con, owner: str) -> None:
    """Populate missing documents in SQL. No body scan for unchanged messages."""
    con.execute("""
        INSERT INTO mail_docs(owner, message_id, subject, sender, labels, body)
        SELECT e.owner_email, e.id, coalesce(e.subject,''),
               coalesce(e.sender,'') || ' ' || coalesce(e.sender_email,'') AS sender,
               coalesce(e.action_label,'') || ' ' || coalesce(e.priority_label,'') || ' ' ||
               coalesce(e.dept_label,'') || ' ' || coalesce(e.email_type_label,'') AS labels,
               coalesce(nullif(e.body,''),e.body_preview,'') || ' ' || coalesce(e.snippet,'')
        FROM emails e
        WHERE e.owner_email=? AND NOT EXISTS(
            SELECT 1 FROM mail_docs d
            WHERE d.owner=e.owner_email AND d.message_id=e.id AND d.part=0
        )""", (owner,))


def index_attachments(owner_email: str, message: dict, service=None) -> int:
    """Call after the email is stored. Reuse previously fetched immutable Gmail files."""
    key = (owner_email, message["id"])
    check = "SELECT 1 FROM emails WHERE owner_email=? AND id=?"
    with _db(owner_email) as con:
        if not con.execute(check, key).fetchone():
            return 0
        previous = con.execute("""
            SELECT count(*), sum(status='unavailable') FROM mail_docs
            WHERE owner=? AND message_id=? AND part>0""", key).fetchone()
        if previous[0] and not previous[1]:
            return previous[0]
    files = list(extract_files(message, service))
    if not files:
        return 0
    with _db(owner_email) as con:
        con.execute("BEGIN IMMEDIATE")
        if not con.execute(check, key).fetchone():
            return 0
        con.execute("DELETE FROM mail_docs WHERE owner=? AND message_id=? AND part>0", key)
        con.executemany("""
            INSERT INTO mail_docs(owner,message_id,part,filename,size,body,digest,status,preview)
            VALUES(:owner,:id,:part,:filename,:size,:body,:digest,:status,:preview)""",
                        [dict(f, owner=owner_email, id=message["id"], preview=preview(f["body"]))
                         for f in files])
    return len(files)


def attachment_metadata(owner_email: str) -> dict[str, list[dict]]:
    files = {}
    with _db(owner_email) as con:
        rows = con.execute(f"""
            SELECT d.message_id,d.filename,d.size,d.status,d.preview AS snippet,
                   (d.digest!='' AND count(*) OVER(PARTITION BY d.digest)>1) AS duplicate
            {_JOIN} WHERE d.owner=? AND d.part>0 ORDER BY d.part""", (owner_email,))
        for row in rows:
            item = dict(row)
            item["duplicate"] = bool(item["duplicate"])
            files.setdefault(item.pop("message_id"), []).append(item)
    return files


def _tokens(query: str) -> list[str]:
    words = list(dict.fromkeys(re.findall(r"[^\W_]+", query.lower())))
    return ([w for w in words if w not in _NOISE] or words)[:20]


def _keywords(owner: str, tokens: list[str]) -> list[int]:
    # Quote individual tokens rather than interpreting raw FTS syntax from the UI.
    match = " OR ".join(f'"{t}"' + ("*" if len(t) >= 4 else "") for t in tokens)
    with _db(owner) as con:
        con.execute("BEGIN IMMEDIATE")
        _sync_bodies(con, owner)
        rows = con.execute(f"""
            SELECT d.doc_id {_JOIN} JOIN mail_fts ON mail_fts.rowid=d.doc_id
            WHERE d.owner=? AND mail_fts MATCH ?
            ORDER BY bm25(mail_fts,5,4,3,2,1),e.received_at DESC LIMIT 60""", (owner, match))
        return [r[0] for r in rows]


def _semantic(owner: str, query: str, keywords: list[int]) -> tuple[list[int], bool]:
    model = local_qa.EMBED_MODEL
    # Embed lexical matches first, then the most recent unindexed messages.
    marks = ",".join("?" for _ in keywords) or "NULL"
    with _db(owner) as con:
        batch = con.execute(f"""
            SELECT d.doc_id,d.subject,d.sender,d.filename,substr(d.body,1,1400)
            {_JOIN} WHERE d.owner=? AND d.model IS NOT ?
            ORDER BY d.doc_id IN ({marks}) DESC, e.received_at DESC LIMIT ?""",
                            (owner, model, *keywords, _BATCH + 1)).fetchall()
    docs = [" ".join(r[1:])[:1800] for r in batch[:_BATCH]]
    target, *vectors = local_qa.embed(query, docs)
    with _db(owner) as con:
        con.executemany("UPDATE mail_docs SET model=?, vector=? WHERE owner=? AND doc_id=?",
                        [(model, v.tobytes(), owner, r[0]) for r, v in zip(batch, vectors)])
        rows = con.execute(f"SELECT d.doc_id,d.vector {_JOIN} WHERE d.owner=? AND d.model=?",
                           (owner, model))
        scores = []
        for doc, data in rows:
            vec = array("f", data)
            if len(vec) == len(target):
                similarity = sum(a * b for a, b in zip(target, vec))
                if similarity >= 0.45:
                    scores.append((similarity, doc))
    return [doc for _, doc in sorted(scores, reverse=True)[:60]], len(batch) > _BATCH


def _sources(owner: str, tokens: list[str], ranked: list[int], limit: int) -> list[dict]:
    if not ranked:
        return []
    marks = ",".join("?" for _ in ranked)
    with _db(owner) as con:
        rows = con.execute(f"{_SELECT} WHERE d.owner=? AND d.doc_id IN ({marks})",
                           (owner, *ranked))
        docs = {r["doc_id"]: r for r in rows}
    results = []
    for idx in ranked:
        if idx not in docs:
            continue
        source = dict(docs[idx])
        source.pop("doc_id")
        text = " ".join(source.pop("body").split())
        lowered = text.lower()
        hits = [lowered.find(word) for word in tokens]
        start = max(0, min((i for i in hits if i >= 0), default=0) - 100)
        source["snippet"] = ("…" if start else "") + text[start:start + 500]
        results.append(source)
        if len(results) >= limit:
            break
    return results


def search(owner_email: str, query: str, limit: int = 10, *,
           ask: bool = False, semantic: bool = False, model: str = "") -> dict:
    """Return sources in citation order. The caller authenticates the mailbox."""
    query = query.strip()[:512]
    tokens = _tokens(query)
    if not tokens:
        raise ValueError("Enter a search term")
    ranked = _keywords(owner_email, tokens)
    mode, notices = "keyword", []
    if semantic:
        try:
            similar, partial = _semantic(owner_email, query, ranked)
            # Reciprocal rank fusion keeps exact matches useful alongside cosine similarity.
            scores = {}
            for order in (ranked, similar):
                for rank, doc in enumerate(order):
                    scores[doc] = scores.get(doc, 0) + 1 / (20 + rank)
            ranked = sorted(scores, key=scores.get, reverse=True)
            mode = "hybrid"
            if partial:
                notices.append("Semantic indexing continues with each search. Keyword search covers all synced mail.")
        except (ValueError, KeyError, TypeError, OSError, RuntimeError):
            notices.append("Local embeddings unavailable. Showing keyword matches.")
    sources = _sources(owner_email, tokens, ranked, max(1, min(limit, 25)))
    answer = ""
    if ask and sources:
        try:
            answer = local_qa.answer(query, sources[:6], model)
            if not answer:
                notices.append("No supported answer found. Review the matching messages.")
        except (ValueError, KeyError, TypeError, OSError, RuntimeError):
            notices.append("Local AI unavailable. Review the matching messages.")
    return dict(answer=answer, sources=sources, mode=mode, notice=" ".join(notices))
