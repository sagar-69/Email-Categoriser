"""Integration coverage using temporary mailboxes, no live Gmail or model calls."""
import base64
import io
import json
import sqlite3
from unittest.mock import Mock

import pytest

from data import store
from data.attachment_text import MAX_BYTES, extract_files
from data.knowledge import attachment_metadata, index_attachments, search
from pipeline import local_qa

ME = "alice@example.test"
OTHER = "bob@example.test"


@pytest.fixture
def mailbox(tmp_db, sample_email):
    store.upsert_email(dict(sample_email, owner_email=ME, priority_label="URGENT"))
    store.upsert_email(dict(sample_email, id="second", owner_email=OTHER, subject="Bob secrets"))
    return tmp_db


def _part(name, raw, mime="text/plain"):
    return dict(filename=name, mimeType=mime,
                body={"data": base64.urlsafe_b64encode(raw).decode().rstrip("=")})


def _message(*parts):
    return {"id": "test-001", "payload": {"parts": [{"parts": list(parts)}]}}


def test_scoped_lazy_index_and_deletion(mailbox):
    assert search(ME, "bob secrets")["sources"] == []
    for term in ["overdue", "who sent 4821?", "URGENT", "billing@vendor.com"]:
        assert [d["id"] for d in search(ME, term)["sources"]] == ["test-001"]
    assert search(OTHER, "Bob secrets")["sources"][0]["id"] == "second"
    with sqlite3.connect(mailbox) as con:
        con.execute("UPDATE emails SET body_preview='x' WHERE owner_email=?", (ME,))
        con.execute("UPDATE emails SET snippet='updated' WHERE owner_email=?", (ME,))
    assert search(ME, "updated")["sources"]
    assert not search(ME, "4821")["sources"]
    with sqlite3.connect(mailbox) as con:
        con.execute("DELETE FROM emails WHERE owner_email=?", (ME,))
        assert not con.execute("SELECT * FROM mail_docs WHERE owner=?", (ME,)).fetchall()
    assert not search(ME, "updated")["sources"]
    assert search(OTHER, "Bob")["sources"]


def test_tokens_cannot_introduce_fts_syntax(mailbox):
    assert not search(ME, '((NOT x) OR "nonexistent" : --*')["sources"]
    with pytest.raises(ValueError):
        search(ME, "*")
    with pytest.raises(ValueError):
        search("", "invoice")


def test_files_scoped_duplicates_and_retained_context(mailbox):
    text = b"hello " * 120 + b"The balance is 4999"
    msg = _message(_part("books.csv", text, "text/csv"), _part("books.txt", text))
    assert index_attachments(OTHER, msg) == 0
    assert index_attachments(ME, msg) == 2
    files = attachment_metadata(ME)["test-001"]
    assert all(x["duplicate"] and x["status"] == "indexed" for x in files)
    assert not attachment_metadata(OTHER)
    assert not search(OTHER, "books")["sources"]
    assert {d["filename"] for d in search(ME, "books")["sources"]} == {"books.csv", "books.txt"}
    assert "balance is 4999" in search(ME, "4999")["sources"][0]["snippet"]


def test_real_pdf_stream_and_corrupt_neighbor(mailbox):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as Name

    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Helvetica")})
    page[Name("/Resources")] = DictionaryObject({
        Name("/Font"): DictionaryObject({Name("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 10 30 Td (Flight Mango) Tj ET")
    page[Name("/Contents")] = writer._add_object(content)
    stream = io.BytesIO()
    writer.write(stream)
    msg = _message(_part("bad.pdf", b"%PDF-no", "application/pdf"),
                   _part("travel.pdf", stream.getvalue(), "application/pdf"))
    index_attachments(ME, msg)
    assert search(ME, "Mango")["sources"][0]["filename"] == "travel.pdf"
    assert attachment_metadata(ME)["test-001"][0]["status"] == "no_text"


def test_external_gmail_files_bounds_and_cache(mailbox):
    raw = {"filename": "resume.txt", "mimeType": "text/plain", "body": {"attachmentId": "item"}}
    msg = _message(raw, dict(raw, mimeType="application/x-executable"),
                   dict(raw, body={"size": MAX_BYTES + 1, "attachmentId": "excess"}))
    service = Mock()
    request = service.users().messages().attachments().get
    request.return_value.execute.return_value = _part("", b"resume text")["body"]
    assert index_attachments(ME, msg, service) == 3
    index_attachments(ME, msg, service)
    assert [r["status"] for r in attachment_metadata(ME)["test-001"]] == [
        "indexed", "unsupported", "too_large"]
    request.assert_called_once_with(userId="me", messageId="test-001", id="item")


def test_optional_image_ocr(monkeypatch):
    monkeypatch.setattr("data.attachment_text.shutil.which", lambda name: "/bin/tesseract")
    caller = Mock(return_value=Mock(stdout=b"image text"))
    monkeypatch.setattr("data.attachment_text.subprocess.run", caller)
    header = b"\x89PNG\r\n\x1a\n....IHDR"
    rows = list(extract_files(_message(
        _part("too-big.png", header + b"\xff" * 8, "image/png"),
        _part("small.png", header + b"\x00\x00\x00\x02" * 2, "image/png"))))
    assert rows[0]["status"] == "no_text"
    assert rows[1]["body"] == "image text"
    caller.assert_called_once()


def test_local_hybrid_ranking_cache_and_grounded_answer(mailbox, monkeypatch):
    requests = []

    def post(endpoint, **data):
        assert "Bob secrets" not in json.dumps(data)
        if endpoint == "show":
            return {"details": {"format": "gguf"}}
        if endpoint == "embed":
            requests.append(data["input"])
            return {"embeddings": [[1, 0] for _ in data["input"]]}
        assert "4821" in data["messages"][1]["content"]
        return {"message": {"content": "Please pay [1]."}}

    monkeypatch.setattr(local_qa, "_post", post)
    monkeypatch.setattr(local_qa.settings, "OLLAMA_MODEL", "local")
    result = search(ME, "outstanding bills", ask=True, semantic=True)
    assert result["mode"] == "hybrid" and result["answer"] == "Please pay [1]."
    assert result["sources"][0]["id"] == "test-001"
    search(ME, "outstanding bills", semantic=True)
    assert list(map(len, requests)) == [2, 1]


def test_no_cloud_and_no_unverified_citations(mailbox, monkeypatch):
    monkeypatch.setattr(local_qa.settings, "OLLAMA_BASE_URL", "https://example.test")
    monkeypatch.setattr(local_qa.requests, "Session", Mock(side_effect=AssertionError))
    result = search(ME, "4821", ask=True, semantic=True)
    assert not result["answer"]
    assert result["mode"] == "keyword" and result["sources"] and result["notice"]

    def post(endpoint, **data):
        return {"details": "local"} if endpoint == "show" else {"message": {"content": "Fake [2]"}}

    monkeypatch.setattr(local_qa.settings, "OLLAMA_MODEL", "local")
    monkeypatch.setattr(local_qa, "_post", post)
    result = search(ME, "4821", ask=True)
    assert not result["answer"] and "No supported" in result["notice"]


def test_same_message_id_account_scoping_and_preview(mailbox, sample_email):
    store.upsert_email(dict(sample_email, owner_email=OTHER, subject="Other secret",
                            body="New office address relocated overseas"))
    msg = _message(_part("bill.txt", b"filler " * 300 + b"Amount due INR 3200 by Monday"))
    index_attachments(ME, msg)
    assert "INR 3200" in attachment_metadata(ME)["test-001"][0]["snippet"]
    assert not search(OTHER, "3200")["sources"]
    assert not search(ME, "relocated")["sources"]
    assert search(OTHER, "relocated")["sources"][0]["subject"] == "Other secret"
    assert not attachment_metadata(OTHER)


def test_progressive_embedding_index_and_model_change(mailbox, sample_email, monkeypatch):
    from data import knowledge

    monkeypatch.setattr(knowledge, "_BATCH", 1)
    store.upsert_email(dict(sample_email, owner_email=ME, id="third"))
    store.upsert_email(dict(sample_email, owner_email=ME, id="fourth"))
    lengths = []

    def post(endpoint, **data):
        if endpoint == "show":
            return {"details": {"format": "gguf"}}
        lengths.append(len(data["input"]))
        return {"embeddings": [[1, 0]] * lengths[-1]}

    monkeypatch.setattr(local_qa, "_post", post)
    monkeypatch.setattr(local_qa, "EMBED_MODEL", "local-a")
    for count in (1, 2, 3):
        result = search(ME, "statement", semantic=True)
        assert len(result["sources"]) == count
        assert bool(result["notice"]) == (count < 3)
    assert len(search(ME, "statement", semantic=True)["sources"]) == 3
    monkeypatch.setattr(local_qa, "EMBED_MODEL", "local-b")
    assert len(search(ME, "statement", semantic=True)["sources"]) == 1
    assert lengths == [2, 2, 2, 1, 2]


def test_refuse_ollama_proxy_remote_or_redirect(monkeypatch):
    from unittest.mock import MagicMock

    session = MagicMock()
    monkeypatch.setattr(local_qa.requests, "Session", lambda: session)
    monkeypatch.setattr(local_qa.settings, "OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    client = session.__enter__.return_value
    response = client.post.return_value
    response.status_code = 302
    with pytest.raises(ValueError):
        local_qa.answer("Private", [{"subject": "Secret"}])
    response.status_code = 200
    response.json.return_value = {"remote_host": "https://example.test"}
    with pytest.raises(ValueError):
        local_qa.answer("Private", [{"subject": "Secret"}])
    assert client.trust_env is False
    assert client.post.call_count == 2
    for call in client.post.call_args_list:
        assert call.kwargs["allow_redirects"] is False
        assert "Private" not in str(call) and "Secret" not in str(call)
