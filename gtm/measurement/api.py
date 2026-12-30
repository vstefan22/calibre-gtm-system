import csv
import io
import json
from collections import Counter
from datetime import timedelta
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import Http404
from rest_framework import serializers
from rest_framework.response import Response
from gtm.clock import now
from gtm.crm.api import CRMView
from gtm.models import Company, Offer
from .diagnostics import comparisons, diagnostics, investigations, response_times
from .events import History, DAY
from .capture import ingest
from .issues import sweep, change
from .metrics import Report
from .models import Issue, Checkpoint
from .registry import (
    RULES,
    KINDS,
    GATES,
    COMMON,
    PROGRESS,
    TYPES,
    MONEY,
    DUE,
    GLOBAL,
    DIMENSIONS,
)

FEEDS = [
    "delivery",
    "replies",
    "voice",
    "calendar",
    "forms",
    "payments",
    "costs",
    "inventory",
]


def page(rows, params):
    p = Paginator(rows, 40).get_page(params.get("page"))
    return dict(
        rows=list(p.object_list),
        page=p.number,
        pages=p.paginator.num_pages,
        total=p.paginator.count,
    )


def issues_summary(at):
    qs = Issue.objects.exclude(state__in=["resolved", "snoozed"]).order_by(
        "severity", "opened"
    )
    point = Checkpoint.objects.filter(name="worker").first()
    return dict(
        count=qs.count(),
        critical=qs.filter(severity="critical").count(),
        stale=not point
        or not point.evaluated
        or point.dirty
        or at - point.evaluated > timedelta(minutes=10),
        last=point.evaluated if point else None,
        first=list(qs.values("id", "title", "severity", "details")[:4]),
    )


class Intelligence(CRMView):
    def get(self, request, section, code=None):
        params = request.query_params
        at = now()
        if section == "summary":
            return Response(issues_summary(at))
        if section == "issues":
            qs = Issue.objects.prefetch_related("history").order_by(
                "severity", "opened"
            )
            if params.get("state") == "active":
                qs = qs.exclude(state__in=["resolved", "snoozed"])
            elif params.get("state"):
                qs = qs.filter(state=params["state"])
            if params.get("q"):
                qs = qs.filter(title__icontains=params["q"])
            result = page(qs, params)
            result["rows"] = [
                dict(
                    id=i.pk,
                    title=i.title,
                    severity=i.severity,
                    state=i.state,
                    owner=i.owner,
                    opened=i.opened,
                    until=i.until,
                    **i.details,
                    history=[
                        dict(action=x.action, note=x.note, at=x.at, actor=x.actor)
                        for x in i.history.all()
                    ],
                )
                for i in result["rows"]
            ]
            return Response(result)
        if section == "audits":
            from .models import Fact

            pending = Fact.objects.filter(
                source="audit", replacement=None, data__result="unknown", offer__in=["", *GATES]
            ).order_by("created_at")
            return Response(
                list(
                    pending.values(
                        "id", "kind", "reference", "data", "offer", "evidence"
                    )[:80]
                )
            )
        if section == "catalog":
            return Response(
                dict(
                    rules=RULES,
                    offers=dict(Offer.choices),
                    common=COMMON,
                    gates=GATES,
                    progress=PROGRESS,
                    types=TYPES,
                    kinds=KINDS,
                    money=MONEY,
                    due=DUE,
                    globalKinds=GLOBAL,
                    dimensions=DIMENSIONS,
                )
            )
        if section == "companies":
            return Response(
                list(
                    Company.objects.filter(name__icontains=params.get("q", ""))
                    .order_by("name")
                    .values("id", "name", "domain")[:60]
                )
            )
        if params.get("as_of"):
            at = min(at, serializers.DateTimeField().run_validation(params["as_of"]))
        h = History(at, known=at if params.get("known") == "1" else None)
        r = Report(h, params)
        if section in ("metrics", "records"):
            if code not in RULES:
                raise Http404
            w = params.get("window")
            if w and int(w) not in RULES[code]["windows"]:
                raise ValueError("Unsupported observation window")
            result = r.metric(code, int(w) if w else None, True)
            rows = result.pop("rows")
            if not code.startswith("V") and code not in ["P6", "E2", "A1", "D6"]:
                result["comparisons"] = comparisons(rows, h.at)
            if params.get("status"):
                rows = [x for x in rows if x["status"] == params["status"]]
            dim = params.get("group", "offer")
            if dim not in DIMENSIONS:
                raise ValueError("Unknown dimension")
            split = {}
            for row in rows:
                entry = row["entry"]
                label = str(
                    entry["data"].get(dim)
                    or h.dim.get(row["company"], {}).get(dim)
                    or "Unknown"
                )
                counts = split.setdefault(label, dict(success=0, mature=0, other=0))
                if row["status"] in ("converted", "missed", "late"):
                    counts["mature"] += 1
                    counts["success"] += int(row["success"])
                else:
                    counts["other"] += 1
            return Response({**result, **page(rows, params), "breakdown": split})
        if section == "forecast":
            return Response(r.plan)
        if section == "events":
            kinds = params.get("kind", "").split(",")
            rows = [
                e.view()
                for e in reversed(h.events)
                if (not kinds[0] or e.kind in kinds)
                and r.match(e)
                and (not params.get("company") or e.unit == params["company"])
            ]
            return Response(page(rows, params))
        if section not in ("overview", "funnel", "diagnostics", "health"):
            raise Http404
        metrics = [r.metric(k) for k in RULES]
        funnel = {}
        for k in "identified screened approved contactable ready scheduled attempt message dial reactivation interest booked held buyer_action qualified paid_offer first_paid first_build".split():
            entries = [e for e in h.index[k] if r.match(e)]
            funnel[k] = dict(
                units=len({e.unit for e in entries if e.unit}),
                events=len(entries),
                people=len({e.data["person"] for e in entries if e.data.get("person")}),
                unidentified=sum(not e.data.get("person") for e in entries),
            )
        return Response(
            dict(
                as_of=at,
                metrics=metrics,
                plan=r.plan,
                finance=r.ledger.summary,
                config=h.config,
                funnel=funnel,
                issues=issues_summary(at),
                gaps=h.gaps,
                feeds={k: h.covered(k) for k in FEEDS},
                losses=Counter(
                    e.data.get("reason") or e.data.get("outcome", "Unknown")
                    for e in h.index["closed"] + h.index["loss"]
                ),
                waiting=len(h.open),
                unanswered_day=sum(at > x.at + DAY for x in h.open.values()),
                diagnostics=diagnostics(h),
                responses=list(response_times(h))[-100:],
                investigations=list(investigations(h, metrics)),
            )
        )

    def post(self, request, section, pk=None):
        at = now()
        actor = request.user.get_username()
        body = request.data
        try:
            if section == "audits":
                from .audits import assess, sample

                if body.get("action") == "sample":
                    return Response({"selected": sample(at, actor)})
                return Response({"results": assess(actor, at, body)})
            if section == "action":
                change(pk, actor, body, at)
                return Response(dict(saved=True))
            if section == "refresh":
                sweep(at, True)
                return Response(issues_summary(at))
            if section not in (
                "agreements",
                "finance",
                "goals",
                "commitments",
                "measurement-imports",
                "events",
            ):
                raise Http404
            rows = body.get("rows")
            if isinstance(rows, list):
                for row in rows:
                    if (
                        isinstance(row, dict)
                        and row.get("source", "manual") == "manual"
                        and "occurred" not in row
                    ):
                        from .models import Fact

                        existing = Fact.objects.filter(
                            source="manual",
                            external=row.get("external"),
                            revision=row.get("revision", 1),
                        ).first()
                        row["occurred"] = (
                            existing.occurred if existing else at
                        ).isoformat()
            if "csv" in body:
                rows = []
                for raw in csv.DictReader(io.StringIO(body["csv"])):
                    row = {k: v for k, v in raw.items() if v}
                    row["data"] = json.loads(row.get("data", "{}"))
                    rows.append(row)
            preview = body.get("apply") is not True
            with transaction.atomic():
                result = ingest(rows, actor, at, preview)
                if not preview:
                    sweep(at, True)
            return Response(dict(results=result, preview=preview))
        except Issue.DoesNotExist:
            raise Http404
        except IntegrityError:
            return Response(
                {"detail": "Duplicate transaction or conflicting evidence."}, status=409
            )
        except (TypeError, KeyError, AttributeError, OverflowError, csv.Error):
            return Response(
                {
                    "detail": "Invalid evidence fields. Check the event type, dates and units."
                },
                status=400,
            )
