from datetime import datetime, timezone

import pytest

from pipeline.mail_rules import parse_rule
from pipeline.workflow_hints import (
    clean_text, deadline, instant, job_hint, risk_signals, suggest_task, unsubscribe_url,
)


@pytest.mark.parametrize(("message", "expected"), [
    ("Submit tomorrow by 6 pm", "2026-12-18 18:00"),
    ("Complete by 5 PM on Friday", "2026-12-18 17:00"),
    ("Assessment due on 3rd January", "2027-01-03 23:59"),
    ("Deadline 2026-12-21 at 15:30", "2026-12-21 15:30"),
    ("Please reply by December 26, 2026 at 5 pm", "2026-12-26 17:00"),
    ("Meeting scheduled next Monday at noon", "2026-12-21 12:00"),
])
def test_date_suggestions(message, expected):
    # 17 December is a Thursday in the user's local time.
    result = deadline(message, datetime(2026, 12, 17, 12).astimezone())
    assert instant(result).strftime("%Y-%m-%d %H:%M") == expected


def test_date_zone_and_ambiguous_input():
    received = instant("2026-03-30T21:00:00+00:00")
    result = deadline("Reply by tomorrow at 8am IST", received)
    assert instant(result).astimezone(timezone.utc) == datetime(2026, 4, 1, 2, 30, tzinfo=timezone.utc)
    assert deadline("Return on 12/03/25", received) is None
    assert deadline("Due tomorrow", None) is None
    assert deadline("Due on February 30", received) is None


def test_quoted_request_is_ignored():
    body = clean_text({"body": "Thanks!\nOn Monday Alice wrote:\nPlease confirm at 6pm tomorrow."})
    assert body == "Thanks!"
    assert suggest_task("Re: Invitation", body, "FYI", None) is None


@pytest.mark.parametrize(("message", "stage"), [
    ("Thank you for applying for SDE Intern at Google", "Applied"),
    ("Interview for SDE Intern at Google", "Interview"),
    ("Assessment for SDE Intern position at Google", "Assessment"),
    ("Offer letter for SDE Intern at Google", "Offer"),
    ("Your application for SDE Intern at Google was rejected after interview", "Rejected"),
])
def test_job_tracker(message, stage):
    assert job_hint(message, "Recruiter", "") == {
        "company": "Google", "role": "SDE Intern", "stage": stage,
    }


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "http://example.org/leave", "https://127.0.0.1/a",
    "https://localhost/unsubscribe", "https://example.org@other.com/a",
    "https://xn--example.org/a", "https://example.org:8000/unsubscribe", "https://[broken",
])
def test_unsubscribe_no_ambiguous_urls(url):
    assert unsubscribe_url(f"<{url}>") is None
    assert unsubscribe_url("<mailto:stop@example.org>, <https://example.org/stop>") == "https://example.org/stop"


def test_suspicious_message_gets_warnings():
    assert risk_signals("Send your password to https://bank@example.net immediately", "")
    assert not risk_signals("Project meeting at 3pm", "")


def test_rule_parser():
    assert parse_rule("Whenever I receive an interview invitation, mark it as urgent and remind me one day before.") == {
        "field": "subject", "pattern": "interview invitation",
        "action": {"priority_label": "URGENT", "remind_hours": 24},
    }
    with pytest.raises(ValueError):
        parse_rule("From @example.org delete all email")
