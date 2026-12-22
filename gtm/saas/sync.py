"""Persist each intent before dispatch. Resolve ambiguous attempts by reading first."""

from collections import Counter, defaultdict
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils.timezone import now

from .bulk import update_rows
from .models import Candidate, CandidateIdentity, SyncBatch, SyncMember
from .providers import LISTS, ProviderError


def groups(candidates, memberships, remove):
    grouped = defaultdict(list)
    for c in candidates:
        current = memberships.get(c.account_id)
        if current is None:
            continue
        target = LISTS[c.status]
        if remove:
            delta = current - {target} if target in current else set()
        else:
            delta = {target} - current
        if delta:
            grouped[tuple(sorted(delta))].append(c.account_id)
    return grouped


def apply_batch(run, apollo, lists, candidates, at):
    from .services import guard

    with transaction.atomic():
        guard(run, lock=True)
        locked = Candidate.objects.select_for_update().in_bulk([c.pk for c in candidates])
        candidates = [locked[c.pk] for c in candidates if locked[c.pk].sync_version == c.sync_version]
        if not candidates:
            return
        if any(c.sync_state == "dispatching" for c in candidates):
            SyncMember.objects.filter(candidate__in=candidates, outcome="dispatching").update(
                outcome="uncertain", reason="Interrupted before confirmation. Reading Apollo state before retry."
            )
        batch = SyncBatch.objects.create(run=run)
        members = SyncMember.objects.bulk_create(
            [SyncMember(batch=batch, candidate=c, desired=c.status, version=c.sync_version) for c in candidates]
        )
        Candidate.objects.filter(pk__in=[c.pk for c in candidates]).update(sync_state="dispatching", synced_at=None)
    apollo.observe.sync_batch = batch
    initial = {}
    observed = {}
    failure = None
    try:
        ids = apollo.resolve_accounts(candidates)
        counts = Counter(ids.values())
        owners = dict(
            CandidateIdentity.objects.filter(
                scope=run.scope, key__in=[f"account:{i}" for i in ids.values()]
            ).values_list("key", "candidate_id")
        )
        resolved = []
        claims = []
        for c in candidates:
            key = ids.get(c.pk)
            alias = f"account:{key}"
            if not key or counts[key] != 1 or owners.get(alias, c.pk) != c.pk:
                continue
            c.account_id = key
            resolved.append(c)
            if alias not in owners:
                claims.append(CandidateIdentity(scope=run.scope, key=alias, candidate=c))
        with transaction.atomic():
            CandidateIdentity.objects.bulk_create(claims)
            update_rows(resolved, ["account_id"])
        keys = [c.account_id for c in resolved]
        observed = apollo.read_memberships(keys, lists) if keys else {}
        initial = observed
        for remove in (False, True):
            updates = groups(resolved, observed, remove)
            for names, accounts in updates.items():
                apollo.change_memberships(accounts, set(names), add=not remove)
            if updates:
                observed = apollo.read_memberships(keys, lists)
    except ProviderError as error:
        failure = error
    with transaction.atomic():
        locked = Candidate.objects.select_for_update().in_bulk([c.pk for c in candidates])
        for member in members:
            c = locked[member.candidate_id]
            remote = observed.get(c.account_id)
            member.observed = {
                "before": sorted(initial.get(c.account_id, [])) if c.account_id in initial else None,
                "after": sorted(remote) if remote is not None else None,
            }
            if c.sync_version != member.version or c.status != member.desired:
                member.outcome = "superseded"
                continue
            if failure:
                c.sync_state = "blocked" if failure.status in {400, 401, 403, 422} else "uncertain"
                c.sync_error = str(failure)[:240]
            elif remote is None:
                c.sync_state = "blocked"
                c.sync_error = "Account identity or membership could not be confirmed uniquely."
            elif remote != {LISTS[c.status]}:
                c.sync_state = "verification_pending"
                c.sync_error = "Managed memberships differ from the decision."
            else:
                c.sync_state = "confirmed"
                c.synced_at = at
                c.sync_error = ""
            if c.sync_state != "confirmed":
                c.synced_at = None
            c.sync_attempts = 0 if c.sync_state == "confirmed" else c.sync_attempts + 1
            if c.sync_attempts >= 5:
                c.sync_state = "blocked"
            c.next_sync = (
                None
                if c.sync_state in {"confirmed", "blocked"}
                else at
                + ((failure.retry if failure else None) or timedelta(minutes=5 * 2 ** min(4, c.sync_attempts - 1)))
            )
            member.outcome, member.reason = c.sync_state, c.sync_error
        update_rows(locked.values(), ["sync_state", "sync_error", "synced_at", "next_sync", "sync_attempts"])
        update_rows(members, ["outcome", "observed", "reason"])
        batch.completed_at = now()
        batch.save(update_fields=["completed_at"])
    apollo.observe.sync_batch = None
    if failure:
        raise failure


def synchronize(run, apollo, at, recovery=False):
    from .services import syncable_candidates

    pending = syncable_candidates(run.scope).order_by("created_at", "pk")
    pending = pending.exclude(sync_state="blocked")
    if recovery:
        pending = pending.filter(Q(next_sync__lte=at) | Q(sync_state__in=["pending", "dispatching"]))
    lists = None
    candidates = []
    if run.scheduled and not recovery:
        # Rotate through the oldest confirmations without rereading the entire account directory.
        candidates = list(
            Candidate.objects.filter(scope=run.scope, synced_at__isnull=False, sync_state="confirmed")
            .exclude(account_id="")
            .order_by("synced_at", "pk")[:100]
        )
        if candidates:
            pending = pending.exclude(pk__in=[c.pk for c in candidates])
            lists = apollo.managed_lists((run.list_snapshot or {}).get("company_lists") or apollo.company_lists())
            # Only resolve individual identities for accounts whose managed status changed.
            seen = apollo.read_memberships([c.account_id for c in candidates], lists)
            unchanged = [c.pk for c in candidates if seen.get(c.account_id) == {LISTS[c.status]}]
            Candidate.objects.filter(pk__in=unchanged, sync_state="confirmed").update(synced_at=at)
            drift = [c for c in candidates if c.pk not in unchanged]
            if drift:
                apply_batch(run, apollo, lists, drift, at)
            candidates = []
    for c in pending.iterator(chunk_size=100):
        if lists is None:
            directory = (run.list_snapshot or {}).get("company_lists")
            if directory is None:
                directory = apollo.company_lists()
            lists = apollo.managed_lists(directory)
        candidates.append(c)
        if len(candidates) == 100:
            apply_batch(run, apollo, lists, candidates, at)
            candidates = []
    if candidates:
        apply_batch(run, apollo, lists, candidates, at)
