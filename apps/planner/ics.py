"""iCalendar (RFC 5545) output for the planner.

Only what the subscription feed needs is implemented: a VCALENDAR with
VEVENTs (timed in UTC or all-day) and optional display alarms.  Content
lines end in CRLF, are folded at 75 octets without splitting a UTF-8
sequence, and TEXT values are escaped.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

CRLF = "\r\n"
MAX_OCTETS = 75
PRODID = "-//StudyMate//Planner 1.0//EN"


def escape_text(value) -> str:
    """Escape a TEXT value: backslash, semicolon, comma and line breaks."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line: str) -> str:
    """Fold a content line so no physical line exceeds 75 octets."""
    if len(line.encode("utf-8")) <= MAX_OCTETS:
        return line
    parts: list[str] = []
    current, size = "", 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > MAX_OCTETS:
            parts.append(current)
            current, size = " ", 1  # continuation lines start with one space
        current += char
        size += width
    parts.append(current)
    return CRLF.join(parts)


def format_utc(value: dt.datetime) -> str:
    """``YYYYMMDDTHHMMSSZ``; naive values are taken to be UTC already."""
    if value.tzinfo is not None:
        value = value.astimezone(dt.timezone.utc)
    return value.strftime("%Y%m%dT%H%M%SZ")


def format_date(value: dt.date) -> str:
    return value.strftime("%Y%m%d")


def one_line(value) -> str:
    """Collapse whitespace, for values shown on one line (summaries)."""
    return " ".join(str(value or "").split())


@dataclass
class Event:
    uid: str
    stamp: dt.datetime
    summary: str
    start: dt.datetime | dt.date
    end: dt.datetime | dt.date
    description: str = ""
    categories: tuple[str, ...] = ()
    url: str = ""
    alarm_before: dt.timedelta | None = None
    transparent: bool = False

    def lines(self) -> list[str]:
        out = ["BEGIN:VEVENT", f"UID:{self.uid}", f"DTSTAMP:{format_utc(self.stamp)}"]
        if isinstance(self.start, dt.datetime):
            out += [f"DTSTART:{format_utc(self.start)}", f"DTEND:{format_utc(self.end)}"]
        else:
            out += [f"DTSTART;VALUE=DATE:{format_date(self.start)}", f"DTEND;VALUE=DATE:{format_date(self.end)}"]
        out.append(f"SUMMARY:{escape_text(one_line(self.summary))}")
        if self.description:
            out.append(f"DESCRIPTION:{escape_text(self.description)}")
        if self.categories:
            out.append("CATEGORIES:" + ",".join(escape_text(c) for c in self.categories))
        if self.url:
            out.append(f"URL:{self.url}")
        out.append(f"LAST-MODIFIED:{format_utc(self.stamp)}")
        out.append("TRANSP:TRANSPARENT" if self.transparent else "TRANSP:OPAQUE")
        if self.alarm_before:
            minutes = int(self.alarm_before.total_seconds() // 60)
            trigger = f"-PT{minutes // 60}H" if minutes % 60 == 0 else f"-PT{minutes}M"
            out += [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{escape_text(one_line(self.summary))}",
                f"TRIGGER:{trigger}",
                "END:VALARM",
            ]
        out.append("END:VEVENT")
        return out


@dataclass
class Calendar:
    name: str
    description: str = ""
    refresh: dt.timedelta = dt.timedelta(hours=1)
    events: list[Event] = field(default_factory=list)

    def to_ics(self) -> str:
        hours = max(1, int(self.refresh.total_seconds() // 3600))
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            f"PRODID:{PRODID}",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:{escape_text(self.name)}",
            f"NAME:{escape_text(self.name)}",
        ]
        if self.description:
            lines += [f"X-WR-CALDESC:{escape_text(self.description)}", f"DESCRIPTION:{escape_text(self.description)}"]
        lines += [f"X-PUBLISHED-TTL:PT{hours}H", f"REFRESH-INTERVAL;VALUE=DURATION:PT{hours}H"]
        for event in self.events:
            lines += event.lines()
        lines.append("END:VCALENDAR")
        return CRLF.join(fold(line) for line in lines) + CRLF
