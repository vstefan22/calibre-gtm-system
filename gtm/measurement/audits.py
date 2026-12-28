"""Draw from original decisions before exposing cases to the operator."""

from random import SystemRandom
from django.db import transaction
from .models import Fact
from .capture import locked, ingest, check
from .events import History


@transaction.atomic
def sample(at, actor):
    locked()
    h = History(at)
    seen = set(
        Fact.objects.filter(kind__in=["audit_approval", "audit_rejection"]).values_list(
            "reference", flat=True
        )
    )
    created = []
    for kind, accepted, size in [
        ("audit_approval", {"pass", "qualified"}, 30),
        ("audit_rejection", {"fail", "rejected"}, 50),
    ]:
        candidates = {}
        for e in h.index["screened"]:
            if e.data.get("result") in accepted and e.id not in seen:
                candidates[e.id] = e
        for e in SystemRandom().sample(
            list(candidates.values()), min(size, len(candidates))
        ):
            created.append(
                dict(
                    source="audit",
                    external=e.id,
                    reference=e.id,
                    kind=kind,
                    offer=e.data.get("offer", ""),
                    occurred=at.isoformat(),
                    evidence=e.evidence or e.id,
                    data=dict(
                        name=h.names.get(e.unit, e.data.get("name", e.unit)),
                        unit=e.unit,
                        result="unknown",
                        rule=e.data.get("rule", "Source decision"),
                        original=e.at.isoformat(),
                        population=len(candidates),
                    ),
                )
            )
    if created:
        ingest(created, actor, at)
    return len(created)


@transaction.atomic
def assess(actor, at, data):
    locked()
    original = Fact.objects.filter(
        pk=data.get("id"), source="audit", replacement=None
    ).first()
    check(
        original and data.get("result") in ("pass", "fail"),
        "Choose a pending screening case",
    )
    check(original.data.get("result") == "unknown", "Case has already been reviewed")
    return ingest(
        [
            dict(
                source="audit",
                external=original.external,
                reference=original.reference,
                kind=original.kind,
                offer=original.offer,
                occurred=original.occurred.isoformat(),
                evidence=data.get("evidence"),
                reason="Historical screening recheck",
                revision=original.revision + 1,
                data={
                    **original.data,
                    "result": data["result"],
                    "reviewed": at.isoformat(),
                },
            )
        ],
        actor,
        at,
    )
