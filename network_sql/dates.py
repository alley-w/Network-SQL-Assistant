"""Resolve supported English day references without asking a model to guess."""
import re
from calendar import month_name
from datetime import date, timedelta

DAY = re.compile(r"\b(today|yesterday|tomorrow)\b", re.IGNORECASE)
OTHER_RELATIVE = re.compile(
    r"\b(?:last|this|next|past|previous|current)\s+(?:(?:\d+|few|several)\s+)?"
    r"(?:hours?|days?|weeks?|months?|years?|weekends?|nights?)\b"
    r"|\b(?:\d+\s+(?:hours?|days?|weeks?|months?|years?)\s+ago|recently|tonight|now)\b",
    re.IGNORECASE,
)

MONTHS = {name.casefold(): number for number, name in enumerate(month_name) if name}
MONTHS |= {name[:3]: number for name, number in MONTHS.items()}
MONTH = r"\b(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b"
NUMBER = r"\b\d{1,2}(?=st\b|nd\b|rd\b|th\b|\b)"
SUFFIX = r"(?:st|nd|rd|th)?"
MONTH_FIRST = rf"(?P<month>{MONTH})\.?\s+(?P<day>{NUMBER}){SUFFIX}"
DAY_FIRST = rf"(?P<day>{NUMBER}){SUFFIX}\s+(?P<month>{MONTH})\.?"
PARTIAL_DATES = [re.compile(pattern, re.IGNORECASE) for pattern in (MONTH_FIRST, DAY_FIRST)]
FULL_DATES = [re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b"),
              *(re.compile(pattern + r",?\s+(?P<year>\d{4})\b", re.IGNORECASE) for pattern in (MONTH_FIRST, DAY_FIRST))]
CLOCK_TIME = re.compile(r"\b\d{1,2}(?::\d{2}|\s*[ap]\.?m\b)", re.IGNORECASE)


class ClarificationRequired(ValueError):
    pass


def resolve_question(question, reference_date=None):
    anchor = None
    if reference_date is not None:
        try:
            anchor = date.fromisoformat(reference_date)
            if anchor.isoformat() != reference_date:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("Reference date must be a valid YYYY-MM-DD date.") from None
    if OTHER_RELATIVE.search(question):
        raise ClarificationRequired("Please replace the relative time period with explicit UTC start and end dates. Only today, yesterday, and tomorrow can be resolved automatically.")
    if DAY.search(question) and anchor is None:
        raise ClarificationRequired("Please supply --reference-date YYYY-MM-DD (UTC), or replace the relative day with an explicit date.")

    def replace(match):
        offset = {"today": 0, "yesterday": -1, "tomorrow": 1}[match.group().lower()]
        try:
            resolved = anchor + timedelta(days=offset)
        except OverflowError:
            raise ValueError("Resolved date is outside the supported calendar range.") from None
        return f"on {resolved.isoformat()} UTC"

    return DAY.sub(replace, question)


def utc_day_bounds(question):
    """Return (day, first instant, next midnight) for each complete calendar date.

    Return nothing when a clock time or an incomplete date makes whole days misleading.
    """
    if CLOCK_TIME.search(question):
        return []
    found = {}
    rest = question
    for pattern in FULL_DATES:
        for match in pattern.finditer(rest):
            month = match["month"].casefold()
            try:
                day = date(int(match["year"]), MONTHS.get(month) or int(month), int(match["day"]))
                following = day + timedelta(days=1)
            except (ValueError, OverflowError):
                return []
            found[day.isoformat()] = (day.isoformat(), f"{day} 00:00:00", f"{following} 00:00:00")
        rest = pattern.sub(" ", rest)
    if any(pattern.search(rest) for pattern in PARTIAL_DATES):
        return []
    return [found[day] for day in sorted(found)]
