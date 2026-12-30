from django.conf import settings
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Q, Count, Exists, OuterRef
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.timezone import now
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI, page_data
from gtm.models import Offer

from .models import (
    ApolloCompany,
    ApolloPage,
    Candidate,
    Exclusion,
    IntakeRun,
    OfferRoute,
    ProviderRequest,
    SyncBatch,
    TheirStackResponse,
    VerificationMember,
)
from .providers import scope
from .ownership.services import summary as ownership_summary
from .services import OFFERS, TARGET, ReviewConflict, cancel, decide_route, review_unmatched, enqueue, run_day, target, visible_run


def run_status(at):
    day = run_day(at)
    current_scope = scope()
    runs = IntakeRun.objects.filter(scope=current_scope)
    run = (
        runs.annotate(active=Q(state__in=["queued", "running"]))
        .order_by("-active", "-day", "-number")
        .first()
    )
    if run and not run.active and not visible_run(run, day):
        run = None
    # Aggregate separately to avoid multiplying counts across unrelated one-to-many joins.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT 'saved', p.offer, count(*), NULL::bigint, NULL::bigint, NULL::text
            FROM saas_apollocompany a JOIN saas_apollopage p ON p.id=a.page_id
            JOIN saas_intakerun r ON r.id=p.run_id WHERE r.scope=%s AND a.state='waiting' GROUP BY p.offer
            UNION ALL SELECT 'qualified',offer,count(*),count(*) FILTER (WHERE manual),NULL,NULL
            FROM saas_candidate WHERE run_id=%s AND status='qualified' GROUP BY offer
            UNION ALL SELECT o.state,o.destination,count(*),NULL,NULL,NULL FROM saas_offerroute o
            JOIN saas_technologycheck t ON t.id=o.verification_id JOIN saas_apollocompany a ON a.id=o.source_id WHERE t.scope=%s AND a.state!='ownership' AND o.state!='closed'
            GROUP BY o.state,o.destination
            UNION ALL SELECT 'technology_review','',count(*),NULL,NULL,NULL FROM saas_candidate c
            JOIN saas_offerroute o ON o.candidate_id=c.id
            JOIN saas_apollocompany a ON a.id=o.source_id WHERE a.state!='ownership' AND o.state='closed' AND c.scope=%s AND c.status='review' AND c.company_id IS NULL
            AND c.sync_state NOT IN ('not_applicable','dispatching')
            UNION ALL SELECT 'sync','',count(*),count(*) FILTER (WHERE sync_state='blocked'),
                count(*) FILTER (WHERE sync_state IN ('verification_pending','uncertain')),max(sync_error) FROM saas_candidate
            WHERE scope=%s AND synced_at IS NULL AND sync_state!='not_applicable' AND organization_id<>'' AND domain<>''
            AND reason NOT IN ('Company identity could not be verified','Company may match an existing CRM entry')
            UNION ALL SELECT 'requests',kind,count(*),sum(provider_credits),sum(estimated_credits),
                count(*) FILTER (WHERE retry)::text FROM saas_providerrequest WHERE run_id=%s GROUP BY kind
            UNION ALL SELECT 'uncertain','',count(*),sum(reserved),NULL,NULL FROM saas_providerrequest
            WHERE run_id=%s AND outcome IN ('dispatching','uncertain') AND provider_credits IS NULL
        """,
            [
                current_scope,
                run and run.pk,
                current_scope,
                current_scope,
                current_scope,
                run and run.pk,
                run and run.pk,
            ],
        )
        rows = cursor.fetchall()
    metrics = {(kind, key): n for kind, key, n, *_ in rows}
    manual = {offer: count for kind, offer, _, count, *_ in rows if kind == "qualified"}
    requests = {k: n for kind, k, n, *_ in rows if kind == "requests"}
    credits = {k: dict(reported=a, estimated=b) for kind, k, _, a, b, _ in rows if kind == "requests"}
    blocked, unverified, pending_error = next(row[3:] for row in rows if row[0] == "sync")
    return {
        "uncertain_credits": next(a or 0 for kind, _, _, a, *_ in rows if kind == "uncertain"),
        "day": run.day if run else day,
        "mode": settings.SAAS_MODE,
        "state": run.state if run else "idle",
        "run_id": run.pk if run else None,
        "generation": run.generation if run else None,
        "phase": run.phase if run else "",
        "scheduled": settings.SAAS_SCHEDULE,
        "cancelled": bool(run and run.cancelled_at),
        "manual_review_pending": metrics["technology_review", ""] + sum(metrics.get(("review", o), 0) for o in OFFERS),
        "offers": [
            {
                "id": offer,
                "name": Offer(offer).label,
                "qualified": metrics.get(("qualified", offer), 0),
                "saved": metrics.get(("saved", offer), 0),
                "target": target(run, offer) if run else TARGET,
                "saved_crossovers": metrics.get(("ready", offer), 0),
                "manual_qualified": manual.get(offer, 0),
                "problem": run.problems.get(offer, "") if run else "",
            }
            for offer in OFFERS
        ],
        "requests": requests,
        "retries": sum(int(err) for kind, *_, err in rows if kind == "requests"),
        "credits": credits,
        "screening_stopped": bool(run and run.problems.get("screening_stopped")),
        "provider_problem": run.problems.get("provider", "") if run else "",
        "sync_blocked": blocked,
        "sync_unverified": unverified,
        "ownership": ownership_summary(dashboard=True),
        "sync_pending": metrics["sync", ""],
        "sync_error": (run.problems.get("sync", "") if run else "") or pending_error or "",
    }


class CancelRequest(serializers.Serializer):
    run_id = serializers.UUIDField()
    generation = serializers.UUIDField()


class IntakeAPI(WorkspaceAPI):
    def get(self, request):
        return Response(run_status(now()))

    def post(self, request):
        at = now()
        if request.data.get("action") == "cancel":
            form = CancelRequest(data=request.data)
            form.is_valid(raise_exception=True)
            if not cancel(at=at, **form.validated_data):
                return Response({"detail": "That screening run is no longer active."}, status=409)
        else:
            key = serializers.UUIDField().run_validation(request.data["key"]) if "key" in request.data else None
            enqueue(at, manual=True, start_key=key)
        return Response(run_status(at), status=202)


class ApolloCandidatesAPI(WorkspaceAPI):
    def get(self, request, candidate_id=None):
        items = ApolloCompany.objects.filter(page__run__scope=scope(), page__offer__in=OFFERS).select_related("page__run")
        if candidate_id:
            item = get_object_or_404(items, pk=candidate_id)
            return Response(
                {
                    "company": item.payload,
                    "filters": item.page.filters,
                    "page_problem": item.page.problem,
                    "reason": item.reason,
                }
            )
        page = Paginator(items.order_by("-page__created_at", "position"), 50).get_page(request.query_params.get("page"))
        return Response(
            {
                "page": page_data(page),
                "rows": [
                    {
                        "id": item.pk,
                        "name": item.company.get("name", ""),
                        "domain": item.company.get("domain", ""),
                        "offer": Offer(item.page.offer).label,
                        "fetched_at": item.page.created_at,
                        "state": item.get_state_display(),
                        "reason": item.reason,
                    }
                    for item in page
                ],
            }
        )


def technology_reviews():
    return Candidate.objects.filter(
        scope=scope(), status=Candidate.Status.REVIEW, company_id=None, offerroute__state="closed",
    ).exclude(offerroute__source__state="ownership").exclude(sync_state__in=["not_applicable", "dispatching"])


class ManualReviewAPI(WorkspaceAPI):
    def get(self, request):
        items = (
            OfferRoute.objects.filter(
                Q(state=OfferRoute.State.REVIEW) | Q(candidate__in=technology_reviews()),
                verification__scope=scope(),
            )
            .exclude(source__state="ownership")
            .select_related("source__page", "candidate")
            .order_by("created_at", "pk")
        )
        query = request.query_params.get("q", "").strip()[:253]
        if query:
            items = items.filter(Q(source__company__domain__icontains=query) | Q(source__company__name__icontains=query))
        page = Paginator(items, 50).get_page(request.query_params.get("page"))
        return Response(
            {
                "page": page_data(page),
                "rows": [
                    {
                        "id": item.pk,
                        "decision_id": item.candidate_id,
                        "sync_version": item.candidate.sync_version if item.candidate_id else None,
                        "reason": item.candidate.reason if item.candidate_id else "",
                        "company_name": item.source.company["name"],
                        "domain": item.source.company["domain"],
                        "source_offer": item.source.page.offer,
                        "proposed_offer": item.destination,
                        "missing_facts": item.missing_facts,
                        "signals": item.evidence.get("signals", {}),
                        "apollo": {
                            "company": item.source.payload,
                            "filters": item.source.page.filters,
                            "fetched_at": item.source.page.created_at,
                        },
                    }
                    for item in page
                ],
            }
        )


class ReviewRequest(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["qualify", "disqualify"])
    offer = serializers.ChoiceField(choices=OFFERS, required=False)
    evidence = serializers.CharField(min_length=12, max_length=1000, required=False)

    def validate(self, attrs):
        if attrs["decision"] == "disqualify" and "offer" in attrs:
            raise serializers.ValidationError("Only a qualification can select an offer.")
        return attrs


class ManualReviewDecisionAPI(WorkspaceAPI):
    def post(self, request, route_id):
        form = ReviewRequest(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            route = decide_route(scope(), route_id, actor=request.user, at=now(), **form.validated_data)
        except ReviewConflict as error:
            return Response({"detail": str(error)}, status=409)
        except OfferRoute.DoesNotExist:
            return Response({"detail": "Manual review not found."}, status=404)
        candidate = route.candidate
        return Response(
            {
                "status": candidate.status,
                "assigned_offer": candidate.offer if candidate.company_id else None,
                "company_id": candidate.company_id,
            }
        )


class ScreeningLogAPI(WorkspaceAPI):
    excluded = False

    def get(self, request):
        if self.excluded:
            rows = Exclusion.objects.filter(run__scope=scope())
        else:
            rows = Candidate.objects.filter(
                scope=scope(), status__in=[Candidate.Status.REVIEW, Candidate.Status.REJECTED]
            )
        if self.excluded:
            rows = rows.values("name", "reason")
        else:
            rows = rows.annotate(
                reviewable=Exists(technology_reviews().filter(pk=OuterRef("pk")))
            ).values("name", "reason", "domain", "offer", "reviewable")
        page = Paginator(rows.order_by("-created_at", "pk"), 50).get_page(
            request.query_params.get("page"),
        )
        return Response({"page": page_data(page), "rows": list(page)})


def company_entry(item):
    state = item.state
    if state == "waiting":
        if item.check_pending:
            state = "verification_pending"
        elif item.check_saved:
            state = "verified_pending_decision"
    candidate = item.decision or (item.offer_route.candidate if hasattr(item, "offer_route") else None)
    return dict(
        id=item.pk,
        name=item.company.get("name") or item.company.get("domain") or "Unknown company",
        domain=item.company.get("domain"),
        offer=candidate.offer if candidate else item.page.offer,
        source_offer=item.page.offer,
        discovery=item.page_id,
        run=item.processed_run_id or item.page.run_id,
        state=state,
        reason=item.reason,
        decision_id=candidate.pk if candidate else None,
        sync_version=candidate.sync_version if candidate else None,
        status=candidate.status if candidate else None,
        sync=candidate.sync_state if candidate else None,
        company=candidate.company_id if candidate else None,
        at=item.created_at,
    )


def inventory():
    from .models import TechnologyCheck

    checks = TechnologyCheck.objects.filter(source_id=OuterRef("pk"))
    return (
        ApolloCompany.objects.filter(page__run__scope=scope())
        .annotate(
            check_pending=Exists(checks.filter(in_flight=True)),
            check_saved=Exists(checks.filter(result__isnull=False)),
        )
        .select_related("page", "decision", "offer_route__candidate")
    )


class ReconcileRequest(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    key = serializers.UUIDField()


class EvidenceDecision(ReviewRequest, ReconcileRequest):
    evidence = serializers.CharField(min_length=12, max_length=1000)


class EvidenceAPI(WorkspaceAPI):
    def post(self, request, entry_id):
        form = EvidenceDecision(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            result = review_unmatched(scope(), entry_id, request.user, now(), **form.validated_data)
        except ReviewConflict as error:
            return Response({"detail": str(error)}, status=409)
        except Candidate.DoesNotExist:
            return Response(status=404)
        return Response({"status": result.status, "assigned_offer": result.offer if result.company_id else None})


class ReconcileAPI(WorkspaceAPI):
    @transaction.atomic
    def post(self, request, entry_id):
        form = ReconcileRequest(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        candidate = get_object_or_404(Candidate.objects.select_for_update(), pk=entry_id, scope=scope())
        if candidate.reconcile_key == data["key"]:
            return Response({"state": candidate.sync_state})
        if candidate.sync_version != data["version"] or candidate.sync_state in {"dispatching", "not_applicable"}:
            return Response({"detail": "Refresh this decision before requesting reconciliation."}, status=409)
        if Candidate.objects.filter(reconcile_key=data["key"]).exists():
            return Response({"detail": "Request already used."}, status=409)
        candidate.reconcile_key = data["key"]
        candidate.sync_version += 1
        candidate.sync_attempts = 0
        candidate.sync_state = "uncertain" if not candidate.account_id else "pending"
        candidate.synced_at = None
        candidate.next_sync = now()
        candidate.save(
            update_fields=["reconcile_key", "sync_version", "sync_attempts", "sync_state", "synced_at", "next_sync"]
        )
        return Response({"state": "queued"}, status=202)


class LedgerAPI(WorkspaceAPI):
    def get(self, request, section, entry_id=None):
        workspace = scope()
        params = request.query_params
        query = params.get("q", "").strip()[:253]
        rows = None
        if section == "companies":
            items = inventory()
            if query:
                items = items.filter(Q(company__name__icontains=query) | Q(company__domain__icontains=query))
            if params.get("state") == "verification_pending":
                items = items.filter(state="waiting", check_pending=True)
            elif params.get("state") == "verified_pending_decision":
                items = items.filter(state="waiting", check_saved=True)
            elif params.get("state"):
                items = items.filter(state=params["state"])
            if params.get("offer"):
                items = items.filter(page__offer=params["offer"])
            if params.get("status"):
                items = items.filter(
                    Q(decision__status=params["status"]) | Q(offer_route__candidate__status=params["status"])
                )
            if params.get("run"):
                key = serializers.UUIDField().run_validation(params["run"])
                items = items.filter(Q(processed_run=key) | Q(page__run=key))
            rows = items
        elif section == "runs":
            rows = IntakeRun.objects.filter(scope=workspace).values(
                "id", "created_at", "number", "day", "state", "phase", "problems", "cancelled_at"
            )
        elif section == "discovery-batches":
            rows = (
                ApolloPage.objects.filter(run__scope=workspace)
                .annotate(size=Count("companies"))
                .values("id", "run_id", "created_at", "offer", "number", "problem", "size")
            )
        elif section in ("verification-batches", "provider-requests", "credits"):
            events = ProviderRequest.objects.filter(run__scope=workspace)
            if section == "verification-batches":
                events = events.filter(kind="theirstack")
            rows = events.annotate(size=Count("members")).values(
                "id",
                "created_at",
                "run_id",
                "kind",
                "outcome",
                "size",
                "reserved",
                "provider_credits",
                "estimated_credits",
                "operation",
                "retry",
                "slot",
            )
        elif section == "synchronization":
            rows = Candidate.objects.filter(scope=workspace)
            if query:
                rows = rows.filter(Q(name__icontains=query) | Q(domain__icontains=query))
            if params.get("state") == "unverified":
                rows = rows.filter(sync_state__in=["verification_pending", "uncertain"])
            elif params.get("state"):
                rows = rows.filter(sync_state=params["state"])
            rows = rows.values(
                "id",
                "name",
                "domain",
                "created_at",
                "run_id",
                "offer",
                "status",
                "sync_state",
                "sync_version",
                "sync_error",
                "sync_attempts",
                "synced_at",
                "next_sync",
            )
        elif section == "sync-batches":
            rows = (
                SyncBatch.objects.filter(run__scope=workspace)
                .annotate(size=Count("members"))
                .values("id", "created_at", "run_id", "size", "completed_at")
            )
        if rows is None:
            return Response(status=404)
        if entry_id:
            entry = get_object_or_404(rows, pk=entry_id)
            if section == "companies":
                return Response(
                    {
                        **company_entry(entry),
                        "filters": entry.page.filters,
                        "evidence": entry.payload,
                        "decision_evidence": entry.decision.evidence if entry.decision else None,
                        "discovery_run": entry.page.run_id,
                        "position": entry.position + 1,
                        "attempts": list(
                            VerificationMember.objects.filter(verification__source=entry)
                            .order_by("created_at")
                            .values("request_id", "position", "outcome", "result", "created_at", "request__run_id")
                        ),
                        "synchronization": list(
                            entry.decision.sync_history.values(
                                "batch_id", "created_at", "desired", "outcome", "reason", "observed"
                            )
                        )
                        if entry.decision_id
                        else [],
                    }
                )
            if section == "discovery-batches":
                page = ApolloPage.objects.get(pk=entry_id)
                entry["filters"] = page.filters
                entry["request_id"] = page.request_id
                entry["members"] = [company_entry(i) for i in inventory().filter(page_id=entry_id).order_by("position")]
            if section == "verification-batches":
                captures = TheirStackResponse.objects.filter(request_id=entry_id)
                if params.get("raw") == "1":
                    saved = get_object_or_404(captures)
                    return HttpResponse(
                        bytes(saved.body),
                        content_type="text/plain; charset=utf-8",
                        headers={
                            "Cache-Control": "private, no-store",
                            "X-Content-Type-Options": "nosniff",
                            "Content-Security-Policy": "default-src 'none'",
                            "Content-Disposition": f'inline; filename="theirstack-{entry_id}.txt"',
                        },
                    )
                entry["capture"] = captures.values("status", "filters", "captured_at", "truncated", "redacted").first()
                entry["members"] = [
                    dict(
                        id=m.verification.source_id,
                        name=m.verification.domain,
                        discovery=m.verification.source.page_id if m.verification.source else None,
                        position=m.position,
                        state=m.outcome,
                        reason=(m.result or {}).get("reason"),
                        signals=(m.result or {}).get("signals"),
                        status=m.verification.source.decision.status
                        if m.verification.source and m.verification.source.decision
                        else None,
                    )
                    for m in VerificationMember.objects.filter(request_id=entry_id)
                    .select_related("verification__source__decision")
                    .order_by("position")
                ]
            if section in ("provider-requests", "credits"):
                entry["sync_batch"] = ProviderRequest.objects.get(pk=entry_id).sync_batch_id
            if section == "runs":
                entry["batches"] = list(
                    ProviderRequest.objects.filter(run_id=entry_id, kind="theirstack").values_list("id", flat=True)
                )
                entry["pages"] = list(ApolloPage.objects.filter(run_id=entry_id).values_list("id", flat=True))
            if section == "sync-batches":
                entry["members"] = [
                    dict(name=m.candidate.name, state=m.outcome, status=m.desired, reason=m.reason)
                    for m in SyncBatch.objects.get(pk=entry_id).members.select_related("candidate")
                ]
            if section == "synchronization":
                c = Candidate.objects.get(pk=entry_id, scope=workspace)
                entry["history"] = list(
                    c.sync_history.order_by("created_at").values(
                        "batch_id", "outcome", "reason", "observed", "created_at"
                    )
                )
                entry["decision_reason"] = c.reason
                entry["sources"] = list(c.apollocompany_set.values_list("id", flat=True))
            return Response(entry)
        page = Paginator(rows.order_by("-created_at", "pk"), 50).get_page(params.get("page"))
        return Response(
            {"page": page_data(page), "rows": [company_entry(i) if section == "companies" else i for i in page]}
        )
