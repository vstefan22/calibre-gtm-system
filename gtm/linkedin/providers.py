"""Editorial stage contracts and a deterministic, offline preview provider."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from django.conf import settings


@dataclass(frozen=True)
class Evidence:
    id: str
    kind: str
    title: str
    excerpt: str
    permitted: bool
    author_confirmed: bool
    available: bool
    retrieved_on: date | None
    url: str = ""


@dataclass(frozen=True)
class Idea:
    angle: str
    reader: str
    takeaway: str
    tags: tuple[str, ...]
    format: str = "text"
    source_ids: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()
    date_sensitive: bool = False
    evergreen: bool = True


@dataclass(frozen=True)
class MinerInput:
    week: date
    materials: tuple[Evidence, ...]
    prior_angles: tuple[str, ...]
    directions: tuple[str, ...]


@dataclass(frozen=True)
class Mining:
    ideas: tuple[Idea, ...]
    usage: dict | None = None
    research: tuple[dict, ...] = ()


@dataclass(frozen=True)
class WriterInput:
    idea: Idea
    author: str
    samples: tuple[str, ...]
    preferences: tuple[str, ...]
    approved_examples: tuple[str, ...]
    materials: tuple[Evidence, ...]
    style: dict | None = None
    correction: dict | None = None


@dataclass(frozen=True)
class Draft:
    copy: str
    format: str
    asset_ids: tuple[str, ...]
    claim_candidates: tuple[str, ...] = ()
    usage: dict[str, int | float] | None = None
    quote_hook: str = ""


@dataclass(frozen=True)
class ReviewerInput:
    copy: str
    format: str
    day: date | None
    date_sensitive: bool
    sources: tuple[Evidence, ...]
    assets: tuple[Evidence, ...]
    claim_candidates: tuple[str, ...] = ()
    style: dict | None = None
    preferences: tuple = ()
    samples: tuple = ()


@dataclass(frozen=True)
class Finding:
    text: str
    start: int
    end: int
    kind: str
    source: str | None
    finding: str
    rationale: str


@dataclass(frozen=True)
class Verdict:
    decision: str
    rationale: str
    checks: tuple[Finding, ...]
    usage: dict[str, int | float] | None = None
    style_feedback: str = ""


class EditorialProvider(Protocol):
    def mine(self, data: MinerInput) -> Mining: ...
    def draft(self, data: WriterInput) -> Draft: ...
    def review(self, data: ReviewerInput) -> Verdict: ...


class ProviderUnavailable(Exception):
    pass


class ProviderBlocked(ProviderUnavailable):
    """An operator action is required before retrying."""


TOPICS = (
    ("The notebook away from my desk", "founders", "personal", "Leave room to notice a thought before turning it into work."),
    ("The smallest decision worth writing down", "founders", "founder journey", "Write down the trade-off in a decision while the context is fresh."),
    ("A useful error message has a next step", "engineers", "technical work", "Give the person reading an error a safe next action."),
    ("What ownership actually asks of a team", "buyers", "owning versus renting", "Compare ownership obligations alongside the subscription invoice."),
    ("A rescue starts with the path people cannot finish", "product owners", "rescue", "Choose a concrete failing journey to stabilize before planning a rewrite."),
    ("A small map of a costly handoff", "operators", "operations", "Trace where work or context changes hands."),
    ("A result that needs corroboration", "buyers", "case results", "Inspect the actual measurement and permission before publishing."),
    ("A useful question before replacing a reporting tool", "buyers", "discovery", "Identify whose decision a report supports before changing the tool."),
    ("A different way to scope the first release", "product teams", "delivery", "Name a finished workflow before listing features."),
    ("A decision to leave a system alone", "engineers", "maintenance", "Define what would justify revisiting a working system."),
    ("The blank page in a handover", "operators", "handover", "Ask what the next person needs to make the decision alone."),
    ("A test case that explains the job", "engineers", "testing", "Write a concrete example that makes the desired behavior checkable."),
    ("A simpler way to compare trade-offs", "buyers", "commercial judgment", "Write down which assumption changes the buying decision."),
    ("An afternoon with no plan", "founders", "personal reflection", "Leave time that has no business obligation attached."),
    ("What to write before asking for a quote", "buyers", "scoping", "Describe the user and the result they need."),
)
ANECDOTE = "I keep a paper notebook away from my desk."
UNSUPPORTED = "Our last software rescue reduced operating costs by 47%."
DATE_LANGUAGE = re.compile(r"\b(today|tomorrow|yesterday|this weekend|next week|last week|this (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday))\b", re.I)
PERSONAL_FACT = re.compile(r"\b(?:I|we|my team|our team)\s+(?:built|shipped|worked|earned|keep|kept|spent|led|started|founded|lost|won|reduced|met|have|graduated|remember|used|learned|ran|was|were|am|are|wrote|saw|lived|moved)\b", re.I)
QUANTIFIED = re.compile(r"\d|[“”\"]|\b(?:percent|million|billion|doubled|halved)\b", re.I)
JUDGMENT = re.compile(r"^(?:I (?:would|prefer|think|believe|look for|value)|My (?:view|advice)|Try|Write|Use|Ask|Keep|Leave|Trace|Start|Compare|Choose|Name|Give|Describe|Define|Identify|Pick|Before|Instead|For example|Consider|When)\b", re.I)


def dated(copy):
    return bool(DATE_LANGUAGE.search(copy))


class FixtureProvider:
    def mine(self, data: MinerInput) -> Mining:
        previous = {angle.casefold() for angle in data.prior_angles}
        note = next((source for source in data.materials if ANECDOTE in source.excerpt and source.author_confirmed), None)
        asset = next((source for source in data.materials if source.kind == "asset"), None)
        research = next((source for source in data.materials if source.kind in {"public", "case"} and source.available
                         and source.permitted and len(source.excerpt.splitlines()[0] if source.excerpt else "") <= 280
                         and source.excerpt), None)
        candidates = []
        for index, (angle, reader, tag, takeaway) in enumerate(TOPICS):
            if angle.casefold() in previous:
                continue
            sources = (note.id,) if index == 0 and note else (asset.id,) if index == 5 and asset else ()
            gaps = ("Add an author-confirmed founder note.",) if index == 0 and not note else ()
            candidates.append(Idea(angle, reader, takeaway, (tag,), "image" if index == 5 else "text", sources, gaps))
        if research and "what the underlying source actually says" not in previous:
            candidates.insert(7, Idea(
                "What the underlying source actually says", "practitioners",
                "Use the underlying example to check the scope of the conclusion.", ("research",), source_ids=(research.id,),
            ))
        direction = " ".join(data.directions).casefold()
        topics = {"personal", "founder journey"} if "firsthand" in direction else set()
        topics.update(tag for item in candidates for tag in item.tags if tag in direction)
        if topics and ("more" in direction or "less" in direction):
            candidates.sort(key=lambda item: bool(topics & set(item.tags)), reverse="less" not in direction)
        return Mining(tuple(candidates[:9]))

    def draft(self, data: WriterInput) -> Draft:
        idea = data.idea
        style = " ".join((*data.preferences, *data.samples, *data.approved_examples)).casefold()
        assets = tuple(source.id for source in data.materials if source.kind == "asset" and source.id in idea.source_ids)
        if idea.angle == TOPICS[0][0]:
            body = ANECDOTE + "\n\nI prefer to leave some thoughts on the page before deciding which ones need work."
        elif idea.angle == TOPICS[6][0]:
            body = UNSUPPORTED + "\n\nAsk what was measured before repeating the number."
        elif idea.tags == ("research",):
            body = data.materials[0].excerpt.splitlines()[0].strip() + "\n\n" + idea.takeaway
        else:
            body = idea.takeaway
            if "short" not in style and "concise" not in style:
                detail = {
                    "technical work": "Ask what someone should do after a failed save. Give them the next step beside the error.",
                    "owning versus renting": "Write down who will maintain integrations after launch. Compare that commitment with the subscription.",
                    "rescue": "Start with an example a customer can describe. Ask which step prevents them from getting the job done.",
                    "operations": "Trace one request from arrival to completion. Name the decision at each handoff.",
                    "discovery": "Ask what someone would do differently after reading the report. Leave space to remove the report altogether.",
                    "delivery": "Choose one person and a task they can finish. Describe what completion looks like in their words.",
                }.get(next(iter(idea.tags), ""), "Write the example in plain language. Ask which part of the decision it changes.")
                body += "\n\n" + detail
        return Draft(body, idea.format, assets, (body.split("\n", 1)[0],) if QUANTIFIED.search(body) else (),
                     quote_hook=idea.takeaway if idea.takeaway in body else "")

    def review(self, data: ReviewerInput) -> Verdict:
        findings = []
        for match in re.finditer(r"[^\n.!?]+(?:[.!?]+|(?=\n|$))", data.copy):
            sentence = match.group().strip()
            if not sentence:
                continue
            personal = bool(PERSONAL_FACT.search(sentence))
            factual = personal or QUANTIFIED.search(sentence) or (not JUDGMENT.match(sentence) and not sentence.endswith("?"))
            if not factual:
                continue
            kind = "first_person" if personal else "estimate" if "estimate" in sentence.casefold() else "fact"
            source = next((item for item in data.sources if item.available and item.permitted
                           and sentence.casefold() in item.excerpt.casefold()
                           and (not personal or item.author_confirmed and item.kind in {"note", "transcript", "case"})
                           and (not dated(sentence) or data.day == item.retrieved_on)), None)
            start = match.start() + len(match.group()) - len(match.group().lstrip())
            findings.append(Finding(
                sentence, start, start + len(sentence), kind, source.id if source else None,
                "supported" if source else "unsupported",
                "The approved underlying excerpt contains this wording." if source else
                "Supply an approved underlying excerpt or replace the assertion with a clearly stated judgment.",
            ))
        if any(not source.available or not source.permitted for source in (*data.sources, *data.assets)):
            return Verdict("blocked", "A source or asset is unavailable or lacks publication clearance.", tuple(findings))
        if data.format != "text" and not data.assets:
            return Verdict("blocked", "Attach a usable, cleared file for this format.", tuple(findings))
        if data.date_sensitive and data.day is None:
            return Verdict("blocked", "Choose a publication date and recheck the timing.", tuple(findings))
        if any(item.finding == "unsupported" for item in findings):
            return Verdict("changes_requested", "Resolve the unsupported claims before release.", tuple(findings))
        if len(data.copy.split()) < 8:
            return Verdict("changes_requested", "Develop the opening into a complete, specific post.", tuple(findings))
        rationale = "Reviewed the angle, wording, and underlying evidence." if findings else             "Editorial review complete. The post offers judgment or advice with no material external claims."
        return Verdict("ready", rationale, tuple(findings))


def provider_for(name=None, owner=None) -> EditorialProvider:
    name = name or settings.LINKEDIN_EDITORIAL_PROVIDER
    if name == "disabled":
        raise ProviderBlocked("Open ChatGPT subscription and enable subscription usage for LinkedIn Content.")
    if name == "fixture" and settings.LINKEDIN_EDITORIAL_PROVIDER == "fixture":
        return FixtureProvider()
    if name == "openai_chatgpt" and owner is not None:
        from .openai_editorial import ChatGPTEditorialProvider
        return ChatGPTEditorialProvider(owner)
    raise ProviderUnavailable("The configured editorial provider is unavailable. Check the preview configuration and retry.")
