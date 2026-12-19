"""Conservative, local suggestions. Never performs actions on a remote account."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
import re

from dateutil.parser import parse as parse_date

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?"
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_NUM = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = (
    rf"\d{{4}}-\d{{2}}-\d{{2}}|(?:{_MONTH}\.? +{_NUM}|{_NUM} +{_MONTH}\.?)(?:,? +20\d{{2}})?"
    rf"|today|tonight|tomorrow|(?:next +)?{_DAY}"
)
_TIME = r"(?:\d{1,2}(?::\d{2})?\s*[ap]m|\d{1,2}:\d{2}|noon)"
_DEADLINE = re.compile(
    rf"\b(?P<date>{_DATE})\b(?:[, ]*(?:at |by |before )?(?P<time>{_TIME})\b)?"
    r"(?: *(?P<zone>UTC|GMT|IST|P[SD]T|E[SD]T)\b)?", re.I
)
_CONTEXT = re.compile(
    r"\b(?:by|before|on|expires?|expir(?:y|ing)|deadline|due|until|ends?|scheduled|"
    r"appointment|interview|assessment|tomorrow|today|tonight|meeting|submit|complete|confirm)\b", re.I
)
_REQUEST = re.compile(
    r"\b(?:(?:please|kindly|can you|could you|would you|you must|remember to)\s+"
    r"(?!note\b|ignore\b|do not\b|disregard\b)\w+|"
    r"submit|upload|confirm|complete|register|rsvp|pay by|action (?:needed|required))\b", re.I
)
_ZONES = {"UTC": 0, "GMT": 0, "IST": 330, "PDT": -420, "PST": -480, "EDT": -240, "EST": -300}


def instant(value: str | None) -> datetime | None:
    """Use the host's local time zone for dates lacking explicit offsets."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).astimezone()
    except (ValueError, OverflowError, OSError):
        try:
            return parsedate_to_datetime(value).astimezone()
        except (ValueError, TypeError, OverflowError, OSError):
            return None


def deadline(text: str, received: datetime | None) -> str | None:
    """Resolve relative dates against message receipt, never the last inbox refresh.

    Only unambiguous English dates are suggested. Date-only suggestions use the
    end of that local day. Numeric day/month pairs are intentionally ignored.
    """
    if not received:
        return None
    for match in _DEADLINE.finditer(text):
        before = text[max(0, match.start() - 90):match.start()]
        if not _CONTEXT.search(before + match[0]):
            continue
        zone = match["zone"]
        tz = timezone(timedelta(minutes=_ZONES[zone.upper()])) if zone else None
        base = received.astimezone(tz).replace(tzinfo=None)
        day = match["date"].lower()
        try:
            if day in ("today", "tomorrow", "tonight"):
                when = base + timedelta(days=int(day == "tomorrow"))
            elif re.fullmatch(rf"(?:next +)?{_DAY}", day):
                weekday = _WEEKDAYS.index(day.split()[-1][:3])
                delay = (weekday - base.weekday()) % 7
                when = base + timedelta(days=delay or (7 if day.startswith("next") else 0))
            else:
                when = parse_date(day, default=base)
                if not re.search(r"\b\d{4}\b", day) and when.date() < base.date():
                    when = when.replace(year=base.year + 1)
            clock = match["time"]
            if clock is None:
                preceding = re.search(rf"\b({_TIME})\s*(?:on\s+)?$", before, re.I)
                clock = preceding[1] if preceding else "23:59"
            time = parse_date("12:00" if clock.lower() == "noon" else clock,
                              default=datetime(2000, 1, 1)).time()
            return datetime.combine(when.date(), time, tzinfo=tz).astimezone().isoformat()
        except (ValueError, OverflowError):
            continue
    return None


def clean_text(row: dict) -> str:
    """Ignore forwarded/quoted content so an old deadline does not resurface."""
    body = row.get("body") or row.get("body_preview") or row.get("snippet") or ""
    current = re.split(r"(?im)^\s*(?:On [^\n]{1,300}wrote:|>+|--+ ?(?:original|forwarded) message)", body[:12000], 1)[0]
    return re.sub(r"\s+", " ", current).strip()


def suggest_task(subject: str, body: str, action: str, due: str | None) -> str | None:
    if re.search(r"\b(?:no action (?:is )?(?:needed|required)|do not reply to this task)\b", body, re.I):
        return None
    for sentence in re.split(r"(?<=[.!?])\s+", body):
        request = _REQUEST.search(sentence)
        if request:
            return sentence[request.start():].strip()[:220]
    if action == "ACTION_REQUIRED" or (due and _CONTEXT.search(subject)):
        return subject[:220] or "Review this email"
    return None


_JOB_STAGES = (
    ("Rejected", r"not (?:be )?(?:mov(?:e|ing) forward|selected|proceeding)|other candidates|regret to (?:inform|let)|unsuccessful|rejected|decided to pass"),
    ("Offer", r"\b(?:job offer|offer (?:of employment|letter)|offering you|offer you the (?:position|role)|pleased to offer)\b"),
    ("Interview", r"\b(?:interview(?:ing)?|phone screen|technical round)\b"),
    ("Assessment", r"\b(?:assessment|coding (?:test|challenge|round)|take.home (?:task|test))\b"),
    ("Shortlisted", r"\bshortlisted\b"),
    ("Applied", r"\b(?:application (?:received|submitted|confirmation)|received your application|thanks? (?:you )?for applying|thank you for applying|applied (?:for|to))\b"),
)


def job_hint(subject: str, sender: str, body: str) -> dict | None:
    text = f"{subject} — {body[:1600]}"
    if not re.search(r"\b(?:interview|applying|applied|employment|hiring|job|vacancy|recruit\w*|"
                     r"resume|intern(?:ship)?|candidate|shortlisted|offer letter|coding|position|"
                     r"application (?:for|received|submitted)|your application|online assessment)\b", text, re.I):
        return None
    stage = next((s for s, pattern in _JOB_STAGES if re.search(pattern, text, re.I)), None)
    if not stage:
        return None
    role = re.search(
        r"\b(?:for|as) (?!(?:applying|your|submitting|attending|taking|this)\b)(?:the |a |an )?"
        r"([\w +#&/-]{2,70}?)(?: (?:role|position|at|with|on|by)\b|[.,!?:|—]|$)",
        text, re.I,
    )
    company = re.search(r"\b(?:at|with|from) ([A-Z][\w&.-]*(?: [A-Z][\w&.-]*){0,2})\b", text)
    org = re.split(r"\b(?:talent|recruit\w*|careers?|hr|hiring|jobs)\b", sender, 1, flags=re.I)[0].strip(" -|")
    org = company[1] if company else org or sender
    return {"company": org[:120] or "Unknown", "role": role[1].strip() if role else "", "stage": stage}


def safe_https(value: str) -> bool:
    """Reject ambiguous URLs. No network fetch, DNS lookup or redirect handling."""
    if re.search(r'[\x00-\x20\x7f\\<>"\u202a-\u202e\u2066-\u2069]', value):
        return False
    try:
        url = urlsplit(value)
        return bool(url.scheme == "https" and not url.username and "@" not in url.netloc
                    and url.port in (None, 443)
                    and re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", url.hostname or "")
                    and not url.hostname.endswith((".localhost", ".local", ".internal"))
                    and "xn--" not in url.hostname)
    except ValueError:
        return False


def risk_signals(text: str, sender: str) -> list[str]:
    """Local indicators only. Absence of indicators never means a message is safe."""
    warnings = []
    if re.search(r"\b(?:send|share|reply with|enter|validate|verify|provide|confirm)\b.{0,32}"
                 r"\b(?:otp|password|pin|verification code|bank details|cvv|seed phrase)\b", text, re.I):
        warnings.append("Request for a password, verification code or financial information")
    if re.search(r"\b(?:gift cards?|wire transfer|bitcoin|processing fee|refundable deposit)\b", text, re.I):
        warnings.append("Unusual payment request")
    if "xn--" in sender.lower() or re.search(r"\bhttps?://(?:[^/\s]*@|[\d.]+[/:]|[^/\s]*xn--)", text, re.I):
        warnings.append("Unusual sender or link address")
    return warnings


def unsubscribe_url(header: str) -> str | None:
    """Only consider List-Unsubscribe headers. Require the user to review the destination."""
    return next((v for v in re.findall(r"<([^<>]+)>", header[:4096]) if safe_https(v)), None)
