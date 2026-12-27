from django.db import transaction
from gtm.intake import digest
from ..models import OwnershipCheck, OwnershipObservation, ApolloCompany
from ..providers import scope
from ..verification import unpack
from .decisions import RULE, claim_for


def identity(row, claim):
    return digest([row.organization_id, row.domain, claim["parent"].casefold(), claim["parent_domain"], claim["chain"]])


def attach(item, mode):
    row = unpack(item)
    claim = claim_for(row)
    if not claim:
        return None
    job, _ = OwnershipCheck.objects.select_for_update().get_or_create(
        scope=item.page.run.scope, mode=mode, identity=identity(row, claim), rule=RULE, defaults={"claim": claim}
    )
    OwnershipObservation.objects.get_or_create(
        investigation=job, source=item, defaults={"original_state": item.state, "original_reason": item.reason}
    )
    return job


@transaction.atomic
def historical():
    items = ApolloCompany.objects.filter(page__run__scope=scope(), state__in=["excluded", "screened"]).select_related(
        "page__run", "decision"
    )
    jobs = set()
    for item in items:
        if item.decision_id and item.decision.status != "rejected":
            continue
        job = attach(item, "comparison")
        if job:
            jobs.add(job.pk)
    return jobs
