"""A bounded, previewable rule language. Rules never send or delete mail."""
import re
from datetime import timedelta

from pipeline.workflow_hints import instant

_AVAILABLE = {
    "urgent": {"priority_label": "URGENT"},
    "standard": {"priority_label": "STANDARD"},
    "low priority": {"priority_label": "LOW_PRIORITY"},
    "finance": {"dept_label": "FINANCE"},
    "star": {"starred": True},
    "flag": {"starred": True},
    "action required": {"action_label": "ACTION_REQUIRED"},
    "needs reply": {"action_label": "ACTION_REQUIRED"},
    "waiting": {"action_label": "AWAITING_REPLY"},
    "fyi": {"action_label": "FYI"},
    "marketing": {"email_type_label": "MARKETING"},
    "spam": {"email_type_label": "SPAM"},
}
_ACTION = re.compile(
    r"^(?P<condition>.+?)[ ,]+(?:then )?(?:(?:mark|label|set|make|classify|tag|as|it|them|these|is) +)*"
    rf"(?P<verb>{'|'.join(_AVAILABLE)})(?: it| them)?"
    r"(?: and remind me (one|two|\d{1,2}) (hours?|days?) before)?$", re.I
)
EXAMPLES = "Try “From @example.com mark urgent” or “Subject contains invoice mark finance”."


def parse_rule(text: str) -> dict:
    clean = " ".join(text.strip(" .").split())
    parsed = _ACTION.fullmatch(clean)
    if not parsed:
        raise ValueError(EXAMPLES)
    condition = parsed["condition"].strip(", ")
    condition = re.sub(r"^(?:whenever |when |if )?(?:i (?:receive|get) )?(?:(?:an?|the) )?", "", condition, flags=re.I)
    sender = re.fullmatch(r"(?:(?:an? |all |any )?(?:emails?|messages?|mail) )?from ([^\s@]*@[^\s@]+)", condition, re.I)
    subject = re.fullmatch(r"(?:the )?subject (?:contains|includes|has) (.+)", condition, re.I)
    if sender:
        field, pattern = "sender_email", sender[1]
    elif subject:
        field, pattern = "subject", subject[1]
    elif re.match(r"^(?:when(?:ever)?|if) i (?:receive|get) ", clean, re.I):
        field, pattern = "subject", condition
    else:
        raise ValueError(EXAMPLES)
    pattern = pattern.strip(" \"'“”").casefold()
    if not pattern or len(pattern) > 160:
        raise ValueError(EXAMPLES)
    action = _AVAILABLE[parsed["verb"].lower()].copy()
    if parsed[3]:
        value = {"one": "1", "two": "2"}.get(parsed[3].lower(), parsed[3])
        action["remind_hours"] = int(value) * (24 if parsed[4].lower().startswith("day") else 1)
    return {"field": field, "pattern": pattern, "action": action}


def matches(rule: dict, row: dict) -> bool:
    if row.get("is_sent"):
        return False
    value = (row.get(rule["field"]) or "").casefold().strip()
    needle = rule["pattern"]
    if rule["field"] == "subject":
        return needle in value
    return value.endswith(needle) if needle.startswith("@") else value == needle


def reminder(due: str | None, hours: int) -> str | None:
    date = instant(due)
    return (date - timedelta(hours=hours)).isoformat() if date else None
