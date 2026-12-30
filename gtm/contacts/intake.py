from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from gtm.models import OfferAssignment, SourceRun, Evidence, Screening, Offer
from gtm.intake import digest
from .models import Discovery
from .rules import BASE


def queue(assignments):
    Discovery.objects.bulk_create(
        [
            Discovery(assignment=a)
            for a in assignments
            if a.offer in BASE and a.company.domain.endswith(".example")
        ],
        ignore_conflicts=True,
    )


@receiver(post_save, sender=OfferAssignment)
def assigned(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        queue([instance])


@transaction.atomic
def rescue(company, decision, at):
    current = OfferAssignment.objects.filter(company=company).first()
    if current and current.offer != Offer.RESCUE:
        return
    passed = decision.status in ("recurring", "historical")
    if not passed and not current:
        return
    source, _ = SourceRun.objects.get_or_create(
        key=f"rescue:{decision.pk}",
        defaults=dict(
            source="Rescue decision", row_count=1, content_hash=decision.fingerprint
        ),
    )
    evidence, _ = Evidence.objects.get_or_create(
        company=company,
        content_hash=decision.fingerprint,
        defaults=dict(
            source_run=source,
            url=decision.candidate.url,
            observed_at=at,
            facts=decision.details,
            excerpt=decision.status,
        ),
    )
    screening, _ = Screening.objects.get_or_create(
        company=company,
        reason="rescue",
        version="publisher-v1",
        input_hash=digest(str(decision.pk)),
        defaults=dict(
            evidence=evidence,
            results={"rescue": {"status": "pass" if passed else "fail", "checks": {}}},
        ),
    )
    if passed and not current:
        OfferAssignment.objects.create(
            company=company,
            offer=Offer.RESCUE,
            screening=screening,
            reason="Qualified publisher",
        )
