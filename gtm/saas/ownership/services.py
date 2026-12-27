"""Authoritative ownership transitions. Network work never runs in these transactions."""

from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Q, Count
from django.utils.timezone import now

from gtm.intake import serialize_intake
from .. import services as intake
from ..models import ApolloCompany, Candidate, OwnershipRequest, OwnershipCheck, OwnershipReview
from ..providers import scope
from ..verification import unpack
from .decisions import ACTIVE, REVIEW, FINISHED, RULE, claim_for
from .queue import attach, identity


def mode():
    return settings.SAAS_OWNERSHIP_MODE


def failures():
    return OwnershipRequest.objects.filter(error__gt="").exclude(error__startswith="Skipped").values("investigation_id")


def display_mode():
    return "comparison" if mode() == "disabled" else mode()


def summary(*, dashboard=False):
    if dashboard and mode() == "disabled":
        return {"mode": "disabled", "counts": {}, "pending": 0, "failed": 0}
    jobs = OwnershipCheck.objects.filter(scope=scope(), mode=display_mode(), rule=RULE)
    counts = {x["state"]: x["n"] for x in jobs.values("state").annotate(n=Count("pk"))}
    return {
        "mode": mode(),
        "counts": counts,
        "pending": sum(counts.get(s, 0) for s in ACTIVE + REVIEW),
        "failed": jobs.filter(pk__in=failures()).count(),
    }


def refresh_gates(run):
    """Snapshot unresolved identities once per batch instead of querying each clean row."""
    if mode() != "enforced":
        return
    jobs = OwnershipCheck.objects.filter(scope=run.scope, mode="enforced", rule=RULE)
    run.ownership_gates = {}
    for claim, state, expires, signature in jobs.values_list("claim", "state", "expires", "identity"):
        for field in ("domain", "organization_id"):
            if claim.get(field):
                run.ownership_gates.setdefault((field, claim[field]), {})[signature] = (state, expires)


def blocked(run, row):
    if mode() != "enforced":
        return intake.ownership_rejection(row)
    if not hasattr(run, "ownership_gates"):
        refresh_gates(run)
    results = {}
    for field in ("domain", "organization_id"):
        results.update(run.ownership_gates.get((field, getattr(row, field)), {}))
    claim = claim_for(row)
    if claim and identity(row, claim) not in results:
        return "Ownership requires manual release."
    if any(state != "released" or not expiry or expiry <= now() for state, expiry in results.values()):
        return "Ownership requires manual release."
    return ""


def prior_for(item):
    if mode() == "enforced" and item.decision_id and item.decision.status == "review":
        return item.decision
    return None


def restart(job):
    job.cycle += 1
    job.version += 1
    job.state = "queued"
    job.due = job.lease = job.expires = None
    job.attempts = 0
    job.finding = job.relationship = job.reason = ""


def observations(job):
    return list(
        ApolloCompany.objects.select_for_update(of=("self",))
        .filter(ownership__investigation=job)
        .select_related("page__run", "offer_route")
        .order_by("created_at", "position")
    )


def apply_finding(job):
    if mode() != "enforced" or job.mode != "enforced":
        return
    items = observations(job)
    if not items:
        return
    first = items[0]
    row = unpack(first)
    run = first.processed_run or first.page.run
    rejected = job.state in FINISHED
    prior_id = job.candidate_id or first.decision_id
    prior = Candidate.objects.select_for_update().get(pk=prior_id) if prior_id else None
    if prior and prior.sync_state == "dispatching":
        job.state = "retry_pending"
        job.reason = "Waiting for Apollo membership confirmation."
        job.due = now() + timedelta(minutes=5)
        return
    if prior and (prior.status != "review" or prior.company_id):
        raise intake.ReviewConflict("Existing decision changed or is syncing.")
    conflict = intake.local_exclusion(run, row, reviewing=prior)
    if conflict:
        for item in items:
            intake.log_exclusion(run, unpack(item), conflict)
            intake.mark_item(item, "excluded", conflict)
        job.state = "disqualified"
        job.reason = conflict
        return
    records = intake.Decisions()
    reason = job.reason if rejected else "Ownership review required. " + job.reason
    if not prior or rejected:
        candidate = intake.stage_decision(
            records,
            prior.run if prior else run,
            row,
            prior.offer if prior else first.page.offer,
            "rejected" if rejected else "review",
            reason[:320],
            prior.evidence.get("technology") if prior else None,
            first.page.offer,
            prior=prior,
        )
        candidate.evidence["ownership_check"] = str(job.pk)
        _, crm, unresolved, _ = intake.flags_for(run, [first])[first.pk]
        if crm or intake.screening_problem(run, row, unresolved):
            candidate.sync_state = "not_applicable"
        if prior:
            candidate.save()
        records.flush()
        job.candidate = candidate
    else:
        job.candidate = prior
    for item in items:
        item.decision = job.candidate
        item.reason = reason[:320]
        if rejected:
            item.state = "excluded"
            intake.log_exclusion(run, unpack(item), job.reason)
            route = getattr(item, "offer_route", None)
            if route:
                route.state = "closed"
                route.candidate = job.candidate
                route.save(update_fields=["state", "candidate"])
        item.save(update_fields=["decision", "state", "reason"])


@transaction.atomic
def prepare(run, page=None):
    if mode() == "disabled":
        return intake.reject_owned_inventory(run, page=page)
    intake.guard(run, lock=True)
    serialize_intake()
    pending = ApolloCompany.objects.filter(page__run__scope=run.scope).filter(
        Q(state__in=["waiting", "routed"]) | Q(state="screened", decision__status="review")
    )
    if page:
        pending = pending.filter(page=page)
    for item in (
        pending.select_for_update(of=("self",))
        .select_related("page__run", "decision")
        .order_by("created_at", "position")
    ):
        row = unpack(item)
        if not claim_for(row):
            continue
        if mode() == "enforced" and (reason := intake.local_exclusion(run, row, reviewing=item.decision)):
            intake.log_exclusion(run, row, reason)
            intake.mark_item(item, "excluded", reason)
            continue
        job = attach(item, mode())
        if mode() != "enforced":
            continue
        if job.expires and job.expires <= now() and job.state not in FINISHED:
            restart(job)
            job.save()
        if job.state == "released":
            if job.candidate_id and not item.decision_id:
                item.decision_id = job.candidate_id
                item.save(update_fields=["decision"])
            continue
        item.processed_run_id = item.processed_run_id or run.pk
        item.state = "ownership"
        item.reason = "Ownership verification pending"
        item.save(update_fields=["state", "reason", "processed_run"])
        if job.state not in ACTIVE:
            apply_finding(job)
            job.save()
    if mode() == "comparison":
        return intake.reject_owned_inventory(run, page=page)
    refresh_gates(run)


@transaction.atomic
def review(pk, actor, *, key, version, action, note, parent="", domain=""):
    serialize_intake()
    if mode() != "enforced":
        raise intake.ReviewConflict("Comparison is read-only.")
    job = OwnershipCheck.objects.select_for_update().get(pk=pk, scope=scope(), mode="enforced", rule=RULE)
    prior = OwnershipReview.objects.filter(key=key).first()
    if prior:
        if (prior.investigation_id, prior.actor_id, prior.action, prior.note, prior.parent, prior.domain) != (
            job.pk,
            actor.pk,
            action,
            note,
            parent,
            domain,
        ):
            raise intake.ReviewConflict("Review key already used.")
        return job
    if job.version != version or job.state not in REVIEW:
        raise intake.ReviewConflict("Refresh before reviewing this investigation.")
    items = observations(job)
    job.reviews.create(
        key=key,
        actor=actor,
        action=action,
        note=note,
        parent=parent,
        domain=domain,
        previous=dict(state=job.state, claim=job.claim, finding=job.finding, reason=job.reason, cycle=job.cycle),
    )
    job.version += 1
    job.reason = note
    if action in ("recheck", "correct_parent"):
        if action == "correct_parent":
            job.claim = {**job.claim, "parent": parent, "parent_domain": domain, "chain": []}
        restart(job)
    elif action == "disqualify":
        job.state = "disqualified"
        apply_finding(job)
    elif action == "release":
        if job.candidate and job.candidate.sync_state == "dispatching":
            raise intake.ReviewConflict("Wait for Apollo synchronization to finish.")
        job.state = "released"
        job.expires = now() + timedelta(days=90)
        if not items:
            raise intake.ReviewConflict("No linked inventory.")
        for item in items:
            row = unpack(item)
            run = item.processed_run or item.page.run
            conflict = intake.local_exclusion(run, row, reviewing=job.candidate)
            _, crm, unresolved, _ = intake.flags_for(run, [item])[item.pk]
            if conflict or crm or intake.screening_problem(run, row, unresolved):
                raise intake.ReviewConflict(conflict or "Resolve company identity before release.")
            link = job.observations.get(source=item)
            intake.mark_item(item, link.original_state, link.original_reason)
    else:
        job.state = "needs_review"
    job.save()
    return job
