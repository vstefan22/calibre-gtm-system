"""Offline, extractive suggestions. Never edit the saved post."""

import re
from collections import Counter

from .layout import InputError, clean

STOP = set("and are but for from have into its not our that the their this was what when with you your".split())


def hook(value):
    if not isinstance(value, str) or len(value) > 256 or not 1 <= len(value.split()) <= 15:
        return ""
    if re.search(r"(?i)https?://|www\.|#|@|\b(?:follow me|subscribe|comment below|like and share)\b", value):
        return ""
    try:
        return clean(value) if re.search("[A-Za-z]", value) else ""
    except (InputError, OSError):
        return ""


def terms(text):
    return [w for w in re.findall("[a-z]{3,}", text.lower()) if w not in STOP]


def suggestions(revision):
    copy = revision.copy
    counts = Counter(terms(copy))
    takeaway = revision.post.brief.takeaway
    focus = set(terms(takeaway)) if takeaway != "Review before publishing." else set()
    ranked = {}
    for sentence in re.split(r"\n+|(?<=[.!?])\s+", copy.strip()):
        line = hook(sentence.strip())
        if not line or len(line.split()) < 3 or line.endswith((",", ":", ";", "-", "…", "...")):
            continue
        if re.match(r"(?i)^(and|or|because|which|that|so|but)\b", line):
            continue
        words = set(terms(line))
        if not words:
            continue
        score = sum(min(counts[w] - 1, 3) for w in words) + 2 * len(words & focus)
        score += 2 * (len(line.split()) >= 6) + 2 * line.endswith("?")
        score += int(copy.strip().startswith(line) or copy.strip().endswith(line))
        score += 2 * bool(re.match(r"(?i)^(ask|start|stop|choose|write|try|fix|use|before)\b", line))
        ranked.setdefault(line, score)
    picks = {}
    if value := hook(revision.quote_hook):
        picks[value] = "writer"
    for line in sorted(ranked, key=ranked.get, reverse=True):
        picks.setdefault(line, "local")
    return [{"quote": line, "quote_source": source} for line, source in list(picks.items())[:3]]
