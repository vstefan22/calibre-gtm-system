"""Persistent dual-technology checks, batch receipts and budget reservations."""

from datetime import timedelta
from django.db import transaction
from django.db.models import Q
from django.utils.timezone import now

from .bulk import update_rows
from .models import AccountUsage, ApolloCompany, IntakeRun, ProviderRequest, TechnologyCheck, TheirStackResponse, VerificationMember
from .providers import DUAL_CHECK, TECH_SLUGS, CompanyRow, ProviderError, signal_result

RETRY = timedelta(minutes=5)
LOOKUP_COST = 3


def next_month(at):
    return (at.replace(day=28) + timedelta(days=4)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class Verification:
    def __init__(self, run, provider, clock, observe):
        self.run = run
        self.provider = provider
        self.clock = clock
        self.observe = observe
        self.usage_cache = {}

    def submit(self, checks):
        pending = list(checks)
        while pending:
            at = self.clock()
            month = at.date().replace(day=1)
            retry_dates = []
            slots = sorted(self.provider.credits, key=lambda slot: (slot < self.run.theirstack_slot, slot))
            for slot in slots:
                budget = self.provider.credits[slot]
                if (slot, month) not in self.usage_cache:
                    ref = getattr(self.provider, "account_refs", None)
                    if isinstance(ref, dict):
                        account = ref[slot]
                        usage = AccountUsage.objects.filter(
                            scope=self.run.scope, month=month, account_ref=account
                        ).first()
                        if not usage:
                            usage, _ = AccountUsage.objects.get_or_create(
                                scope=self.run.scope, slot=slot, month=month, defaults={"account_ref": account}
                            )
                            if usage.account_ref and usage.account_ref != account:
                                raise ProviderError(
                                    "TheirStack billing identity changed. Reconcile its credit ledger.", 422
                                )
                            if not usage.account_ref:
                                usage.account_ref = account
                                usage.save(update_fields=["account_ref"])
                    else:
                        usage, _ = AccountUsage.objects.get_or_create(scope=self.run.scope, slot=slot, month=month)
                    self.usage_cache[slot, month] = usage
                usage = self.usage_cache[slot, month]
                size = len(pending) if budget is None else min(len(pending), (budget - usage.credits) // LOOKUP_COST)
                if size <= 0:
                    retry_dates.append(next_month(at))
                    continue
                if usage.cooldown_until and usage.cooldown_until > at:
                    retry_dates.append(usage.cooldown_until)
                    continue
                batch = pending[:size]
                with transaction.atomic():
                    event = self.observe("theirstack", slot=slot, reserved=LOOKUP_COST * size)
                    members = VerificationMember.objects.bulk_create(
                        [
                            VerificationMember(request=event, verification=check, position=i)
                            for i, check in enumerate(batch, 1)
                        ]
                    )
                    TechnologyCheck.objects.filter(pk__in=[check.pk for check in batch]).update(in_flight=True)
                    reserve = LOOKUP_COST * size
                    usage.credits += reserve
                    usage.save(update_fields=["credits"])
                try:
                    raw = self.provider.lookup_batch(
                        slot,
                        [check.domain for check in batch],
                        receipt=lambda credits: self.observe.credit(event, credits),
                        capture=lambda **fields: TheirStackResponse.objects.create(request=event, **fields),
                    )
                    results = {check.pk: raw[check.domain] for check in batch}
                    estimate = LOOKUP_COST * sum(
                        data["status"] not in {"missing_company", "no_match"} for data in results.values()
                    )
                except ProviderError as error:
                    if error.status in {402, 429}:
                        usage.cooldown_until = next_month(at) if error.status == 402 else at + (error.retry or RETRY)
                        with transaction.atomic():
                            usage.credits -= reserve
                            usage.save(update_fields=["credits", "cooldown_until"])
                            TechnologyCheck.objects.filter(pk__in=[check.pk for check in batch]).update(in_flight=False)
                            VerificationMember.objects.filter(request=event).update(outcome="declined")
                            ProviderRequest.objects.filter(pk=event.pk).update(
                                estimated_credits=0, outcome="declined", completed_at=now()
                            )
                        raise
                    if error.status in {400, 401, 403, 422}:
                        with transaction.atomic():
                            usage.credits -= reserve
                            usage.save(update_fields=["credits"])
                            TechnologyCheck.objects.filter(pk__in=[check.pk for check in batch]).update(in_flight=False)
                            VerificationMember.objects.filter(request=event).update(outcome="declined")
                            ProviderRequest.objects.filter(pk=event.pk).update(
                                estimated_credits=0, outcome="declined", completed_at=now()
                            )
                        raise
                    results = {check.pk: signal_result("uncertain", reason=str(error)[:320]) for check in batch}
                    estimate = reserve
                with transaction.atomic():
                    used = event.provider_credits if event.provider_credits is not None else estimate
                    usage.credits += used - reserve
                    if used != reserve:
                        usage.save(update_fields=["credits"])
                    uncertain = any(r["status"] == "uncertain" for r in results.values())
                    ProviderRequest.objects.filter(pk=event.pk).update(
                        estimated_credits=estimate, outcome="uncertain" if uncertain else "complete", completed_at=now()
                    )
                    for check, member in zip(batch, members):
                        member.result = check.result = results[check.pk]
                        member.outcome = check.result["status"]
                        check.in_flight = False
                    update_rows(batch, ["result", "in_flight"])
                    update_rows(members, ["result", "outcome"])
                    if self.run.theirstack_slot != slot:
                        IntakeRun.objects.filter(
                            pk=self.run.pk, generation=self.run.generation, cancelled_at=None
                        ).update(theirstack_slot=slot)
                    self.run.theirstack_slot = slot
                if uncertain:
                    raise ProviderError("TheirStack returned an uncertain verification result. Check the batch receipt.", 422)
                pending = pending[size:]
                break
            else:
                raise ProviderError(
                    "All configured TheirStack accounts are temporarily unavailable or out of credits.",
                    retry=min(retry_dates) - at,
                )


def unpack(item):
    return CompanyRow(**item.company, payload=item.payload)


def mark_item(item, state, reason):
    item.state = state
    item.reason = reason
    item.save(update_fields=["state", "reason"])


@transaction.atomic
def recover_check(check):
    if check.in_flight:
        check.in_flight = False
        check.result = signal_result(
            "uncertain", reason="The prior TheirStack request ended without a stored response."
        )
        check.save(update_fields=["in_flight", "result"])
        attempts = check.attempts.filter(outcome="dispatching")
        ProviderRequest.objects.filter(members__in=attempts).update(outcome="uncertain")
        attempts.update(outcome="uncertain", result=check.result)
    return check.result


def batch_checks(run, batch):
    rows = [unpack(item) for item in batch]
    prior = list(
        TechnologyCheck.objects.filter(scope=run.scope)
        .filter(Q(domain__in=[r.domain for r in rows]) | Q(organization_id__in=[r.organization_id for r in rows]))
        .select_related("source__page")
    )
    new = []
    work = []
    for item, row in zip(batch, rows):
        related = [c for c in prior if c.domain == row.domain or c.organization_id == row.organization_id]
        if any(c.domain != row.domain or c.organization_id != row.organization_id for c in related):
            mark_item(item, ApolloCompany.State.HELD, "Conflicting verification identity")
            continue
        if related:
            check = check_for(run, item, related)
        else:
            check = TechnologyCheck(
                scope=run.scope,
                technology=DUAL_CHECK,
                domain=row.domain,
                organization_id=row.organization_id,
                source=item,
            )
            new.append(check)
        work.append((item, check))
    TechnologyCheck.objects.bulk_create(new)
    return work


def check_for(run, item, related):
    row = unpack(item)
    dual = [c for c in related if c.technology == DUAL_CHECK]
    if len(dual) > 1:
        return TechnologyCheck(result=signal_result("uncertain", reason="Multiple prior checks match this identity."))
    if dual:
        recover_check(dual[0])
        return dual[0]

    legacy = [c for c in related if c.technology in TECH_SLUGS and (c.in_flight or c.result is not None)]
    if legacy:
        if len({prior.organization_id for prior in legacy}) > 1:
            return TechnologyCheck(
                result=signal_result("uncertain", reason="Legacy checks identify different companies.")
            )
        signals = {}
        matched_company = False
        missing_company = False
        for prior in legacy:
            result = recover_check(prior)
            status = result["status"]
            if status == "missing_company":
                missing_company = True
            if status in {"matched", "missing_technology"}:
                matched_company = True
                value = {"status": "detected", "source": result} if status == "matched" else {"status": "not_detected"}
                signals[prior.technology] = value if prior.technology not in signals else {"status": "unknown"}
        outcome = "found" if matched_company else "missing_company" if missing_company else "uncertain"
        return TechnologyCheck.objects.create(
            scope=run.scope,
            technology=DUAL_CHECK,
            domain=row.domain,
            organization_id=row.organization_id,
            source=item,
            result=signal_result(outcome, signals=signals),
        )
    return TechnologyCheck.objects.create(
        scope=run.scope, technology=DUAL_CHECK, domain=row.domain, organization_id=row.organization_id, source=item
    )
