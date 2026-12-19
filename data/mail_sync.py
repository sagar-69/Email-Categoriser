"""Import recent received and sent mail, preserving a separate local review state."""
import time
from contextlib import closing

from data import store
from data.fetcher import _parse_message
from data.knowledge import index_attachments


def _details(service, ids):
    found = []
    failures = []

    def collect(request_id, message, exception):
        if exception:
            if getattr(getattr(exception, "resp", None), "status", None) != 404:
                failures.append(request_id)
        else:
            found.append(message)

    for offset in range(0, len(ids), 40):
        batch = service.new_batch_http_request(callback=collect)
        for key in ids[offset:offset + 40]:
            batch.add(service.users().messages().get(userId="me", id=key, format="full"), request_id=key)
        batch.execute()
        yield from found
        found.clear()
    if failures:
        raise RuntimeError("Incomplete Gmail batch")


def sync(owner, service, history=False, progress=None):
    # Overlap by five minutes. Only advance the watermark after a complete
    # response so an interrupted fetch is safe to repeat.
    start = int(time.time())
    with closing(store._conn()) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS mailbox_sync(owner TEXT PRIMARY KEY, watermark INTEGER)")
        row = con.execute("SELECT watermark FROM mailbox_sync WHERE owner=?", (owner,)).fetchone()
        known = {r[0] for r in con.execute(
            "SELECT id FROM emails WHERE owner_email=? AND body IS NOT NULL", (owner,)
        )}
    query = "{in:inbox in:sent} -in:drafts"
    incremental = row and not history
    if incremental:
        query += f" after:{row[0]-300}"
    else:
        query += " newer_than:90d" if history else " newer_than:30d"
    page = None
    imported = 0
    while True:
        response = service.users().messages().list(
            userId="me", q=query, maxResults=100, **({"pageToken": page} if page else {})
        ).execute()
        ids = [r["id"] for r in response.get("messages", []) if r["id"] not in known]
        for message in _details(service, ids):
            record = _parse_message(message)
            if not record:
                raise ValueError("Unreadable message")
            previous = store.load_email_record(record["id"], owner)
            if previous:
                record.pop("is_read")
                record["classified_at"] = previous["classified_at"]
            else:
                record["status"] = "classified" if record["is_sent"] else "pending"
            store.upsert_email({**record, "owner_email": owner})
            try:
                index_attachments(owner, message, service)
            except Exception:
                # Retain the message but retry attachment ingestion next time.
                with closing(store._conn()) as con, con:
                    con.execute("UPDATE emails SET body=NULL WHERE owner_email=? AND id=?", (owner,record["id"]))
                raise
            imported += 1
            if progress:
                progress(imported=imported)
        page = response.get("nextPageToken")
        if not page or not (history or incremental):
            break
    with closing(store._conn()) as con, con:
        con.execute("INSERT OR REPLACE INTO mailbox_sync VALUES (?,?)", (owner, start))
    return imported
