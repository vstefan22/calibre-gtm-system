from uuid import UUID
from django.db import transaction
from django.db.models import Count, Sum
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from gtm.api import WorkspaceAPI
from gtm.clock import now
from gtm.models import OfferAssignment
from gtm.intake import latest_screen
from .models import Discovery, Buyer, Operation, Event, Strategy, Settings
from .services import block, usage, safe_url
from . import rules


def inventory():
    return OfferAssignment.objects.filter(
        offer__in=rules.BASE, company__domain__endswith=".example"
    )


def jobs():
    return Discovery.objects.filter(assignment__in=inventory()).select_related(
        "assignment__company"
    )


def summary(job):
    c = job.assignment.company
    return dict(
        id=job.pk,
        company=c.pk,
        name=c.name,
        offer=job.assignment.offer,
        state=job.state,
        reason=job.reason,
        ready=job.ready,
        first_ready=job.first_ready,
        selected=job.selected,
        workflow=job.workflow,
        context=job.context,
    )


def detail(job):
    buyers = []
    for b in job.buyers.select_related("person", "contact").order_by(
        "position", "person__person"
    ):
        p = b.person
        buyers.append(
            dict(
                id=b.pk,
                name=p.name if b.contact or not p.masked else "Identity pending",
                role=p.title,
                active=bool(b.contact_id and job.active_id == b.contact_id),
                excluded=b.excluded,
                position=b.position,
                decision=b.decision,
                email=b.contact.email
                if b.contact and b.email_status == "verified"
                else "",
                email_status=b.email_status,
                phone=b.contact.phone
                if b.contact and b.phone_status == "verified"
                else "",
                phone_status=b.phone_status,
                linkedin=b.contact.linkedin
                if b.contact and safe_url(b.contact.linkedin)
                else "",
            )
        )
    return {
        **summary(job),
        "buyers": buyers,
        "history": list(
            job.history.order_by("-created_at").values("kind", "at", "data")[:50]
        ),
        "usage": list(
            Operation.objects.filter(buyer__job=job).values(
                "kind", "state", "consumed", "reserved", "at"
            )
        ),
    }


def strategy(offer):
    s = Strategy.objects.filter(offer=offer).order_by("-version").first()
    return dict(
        offer=offer,
        version=s.version if s else 1,
        rules=s.rules if s else rules.defaults(offer),
    )


def config():
    s = Settings.objects.filter(pk=1).first() or Settings(pk=1)
    return model_to_dict(s, exclude=["id"])


def number(data, key):
    value = data.get(key)
    if type(value) is not int or value < 0 or value > 2147483647:
        raise ValidationError("Expected nonnegative whole numbers.")
    return value


def backfill(at, start):
    counts = {"eligible": 0, "blocked": 0, "preserved": 0, "queued": 0, "complete": 0}
    for a in inventory().select_related("company", "discovery").iterator(chunk_size=25):
        j = getattr(a, "discovery", None)
        if j and (
            j.state in ("queued", "running", "pending", "reconciling")
            or j.ready
            and j.selected >= 3
        ):
            counts["complete" if j.ready else "queued"] += 1
            continue
        if block(a.company, latest_screen(a.company), a.offer, at):
            counts["blocked"] += 1
            continue
        if (
            a.company.roster.filter(ended_at=None, recommendation__isnull=True).count()
            >= 3
        ):
            counts["preserved"] += 1
            continue
        counts["eligible"] += 1
        if not j or not j.active_id:
            bucket = (
                "estimated_phone_credits"
                if j
                and j.workflow != "email_first"
                and a.company.country == "US"
                and a.company.hq_verified
                else "estimated_email_credits"
            )
            counts[bucket] = counts.get(bucket, 0) + (
                9 if bucket == "estimated_phone_credits" else 1
            )
        if start:
            if j:
                Discovery.objects.filter(pk=j.pk, lease=None).update(
                    state="queued", due=None
                )
            else:
                Discovery.objects.get_or_create(assignment=a)
    return counts


class ContactsAPI(WorkspaceAPI):
    section = ""

    def get(self, request, pk=None):
        at = now()
        if self.section == "companies":
            a = get_object_or_404(inventory(), company_id=pk)
            return Response(
                detail(a.discovery)
                if hasattr(a, "discovery")
                else {
                    "state": "not started",
                    "ready": False,
                    "selected": 0,
                    "buyers": [],
                    "usage": [],
                    "history": [],
                }
            )
        if self.section == "strategies":
            return Response([strategy(o) for o in rules.BASE])
        if self.section == "settings":
            return Response(config())
        if self.section == "usage":
            return Response(
                list(
                    Operation.objects.order_by("-at").values(
                        "buyer_id", "state", "kind", "at", "reserved", "consumed"
                    )[:250]
                )
            )
        qs = jobs()
        for key, field in [
            ("offer", "assignment__offer"),
            ("state", "state"),
            ("country", "assignment__company__country"),
            ("workflow", "workflow"),
        ]:
            if request.GET.get(key):
                qs = qs.filter(**{field: request.GET[key]})
        if request.GET.get("q"):
            qs = qs.filter(assignment__company__name__icontains=request.GET["q"])
        if self.section == "report":
            from .report import performance

            return Response(performance(qs, at, request.GET.get("by", "offer")))
        offset = (
            int(request.GET.get("offset", 0))
            if request.GET.get("offset", "").isdigit()
            else 0
        )
        return Response(
            dict(
                settings=config(),
                total=qs.count(),
                ready=qs.filter(ready=True).count(),
                states=list(qs.values("state").annotate(total=Count("pk"))),
                roster=list(qs.values("selected").annotate(total=Count("pk"))),
                credits={k: usage(at, k) for k in ("email", "phone")},
                usage=list(
                    Operation.objects.filter(buyer__job__in=qs)
                    .values("kind", "state")
                    .annotate(
                        requests=Count("pk"),
                        reserved=Sum("reserved"),
                        consumed=Sum("consumed"),
                    )
                ),
                jobs=[
                    summary(j) for j in qs.order_by("-updated")[offset : offset + 25]
                ],
            )
        )

    def patch(self, request):
        return self.post(request)

    @transaction.atomic
    def post(self, request, pk=None, action=None):
        from gtm.intake import serialize_intake

        serialize_intake()
        at = now()
        data = request.data
        if not isinstance(data, dict):
            raise ValidationError("Expected an object.")
        if action == "preview":
            return Response(backfill(at, False))
        try:
            key = UUID(str(data["key"]))
        except (KeyError, ValueError):
            raise ValidationError("A unique operation key is required.")
        from gtm.intake import digest

        signature = digest([request.path, str(request.user.pk), data])
        previous = Event.objects.filter(key=key).first()
        if previous:
            if previous.data.get("signature") != signature:
                raise ValidationError("That key already identifies a different action.")
            return Response(previous.data["result"], status=202)
        result = {"accepted": True}
        job = None
        if self.section == "backfill":
            result = backfill(at, True)
        elif self.section in ("settings", "control"):
            s, _ = Settings.objects.select_for_update().get_or_create(pk=1)
            for k in config().keys() & data.keys():
                if k == "paused":
                    if type(data[k]) is not bool:
                        raise ValidationError("Invalid pause value.")
                    s.paused = data[k]
                else:
                    setattr(s, k, number(data, k))
            if s.warning_percent > 100:
                raise ValidationError("Warning percentage must be at most 100.")
            s.save()
            jobs().filter(state="budget").update(due=at)
            result = config()
        elif self.section == "strategies":
            offer = data.get("offer")
            if offer not in rules.BASE:
                raise ValidationError("Unknown offer.")
            current = strategy(offer)
            config_rules = data.get("rules")
            if data.get("version") != current["version"]:
                raise ValidationError("Reload the current strategy.")
            if not isinstance(config_rules, dict) or set(config_rules) != set(
                current["rules"]
            ):
                raise ValidationError("Use hierarchy, profiles and context.")

            def groups(v):
                return (
                    isinstance(v, list)
                    and v
                    and all(isinstance(x, str) and x.strip() for x in v)
                )

            if (
                not groups(config_rules["hierarchy"])
                or not all(
                    isinstance(config_rules[k], dict) for k in ["profiles", "context"]
                )
                or not all(groups(v) for v in config_rules["profiles"].values())
                or not all(isinstance(v, str) for v in config_rules["context"].values())
            ):
                raise ValidationError("Expected ordered title groups.")
            Strategy.objects.create(
                offer=offer, version=current["version"] + 1, rules=config_rules
            )
            result = strategy(offer)
        else:
            if self.section == "companies":
                a = get_object_or_404(inventory(), company_id=pk)
                job, _ = Discovery.objects.get_or_create(assignment=a)
                pk = job.pk
            if self.section == "candidates":
                b = get_object_or_404(Buyer.objects.select_related("person"), pk=pk)
                pk = b.job_id
            job = get_object_or_404(jobs().select_for_update(of=("self",)), pk=pk)
            if job.lease:
                raise ValidationError("Discovery in progress.")
            if self.section == "candidates":
                b.refresh_from_db()
                data = {**data, "buyer": str(b.pk)}
                if action == "audit":
                    if "seconds" in data:
                        number(data, "seconds")
                    if data.get("verdict") not in (
                        "appropriate",
                        "wrong person",
                        "referral",
                    ):
                        raise ValidationError("Select a review outcome.")
                elif action == "verify":
                    if (
                        not safe_url(data.get("source", ""))
                        or not str(data.get("excerpt", "")).strip()
                    ):
                        raise ValidationError(
                            "Use an HTTPS .example source and supporting excerpt."
                        )
                    b.manual = dict(
                        source=data["source"],
                        excerpt=data["excerpt"],
                        at=at.isoformat(),
                        name=b.person.name,
                        title=b.person.title,
                        employer=b.person.domain,
                        confidence="confirmed",
                    )
                elif action in ("replace", "exclude"):
                    b.excluded = True
                elif action == "enrich":
                    if data.get("channel") not in ("email", "phone") or not b.position:
                        raise ValidationError("Select a roster member and channel.")
                    if (
                        data["channel"] == "phone"
                        and job.workflow == "email_first"
                        and not job.assignment.company.enrollment_set.filter(
                            slot=b.slot,
                            state__in=["active", "scheduled"],
                            messages__step=1,
                            messages__sent_at__lte=at,
                        ).exists()
                    ):
                        raise ValidationError("No eligible upcoming telephone step.")
                    if data["channel"] == "phone" and (
                        job.assignment.company.country != "US"
                        or not job.assignment.company.hq_verified
                        or job.active_id != b.contact_id
                    ):
                        raise ValidationError(
                            "An eligible active US buyer is required."
                        )
                    job.request.update(buyer=str(b.pk), channel=data["channel"])
                else:
                    raise ValidationError("Unknown action.")
                b.save()
            elif action == "reorder":
                if not job.buyers.filter(
                    position__isnull=False, pk=data.get("buyer")
                ).exists():
                    raise ValidationError("Select a verified roster member.")
                job.request["primary"] = str(data["buyer"])
            elif action not in ("discover", "refresh", "retry"):
                raise ValidationError("Unknown action.")
            if action != "audit":
                if "workflow" in data:
                    if data["workflow"] not in (
                        "email_first",
                        "call_first",
                        "call_only",
                    ):
                        raise ValidationError("Invalid workflow.")
                    if job.assignment.company.enrollment_set.filter(
                        state__in=["pending", "active", "scheduled", "stopping"]
                    ).exists():
                        raise ValidationError(
                            "An existing cadence owns its opening channel."
                        )
                    job.workflow = data["workflow"]
                job.state = "queued"
                job.due = None
                job.save()
            result.update(job=str(job.pk))
        Event.objects.create(
            key=key,
            job=job,
            at=at,
            kind=action or self.section,
            data={
                "actor": str(request.user.pk),
                "input": data,
                "result": result,
                "signature": signature,
            },
        )
        return Response(result, status=202)


urlpatterns = [
    path(section + "/", ContactsAPI.as_view(section=section))
    for section in (
        "settings",
        "control",
        "dashboard",
        "strategies",
        "jobs",
        "usage",
        "report",
    )
]
urlpatterns += [path("companies/<uuid:pk>/", ContactsAPI.as_view(section="companies"))]
urlpatterns += [
    path(
        section + "/<uuid:pk>/" + action + "/",
        ContactsAPI.as_view(section=section),
        {"action": action},
    )
    for section, actions in {
        "companies": ["discover", "refresh", "reorder"],
        "candidates": ["audit", "replace", "exclude", "verify", "enrich"],
        "jobs": ["retry"],
    }.items()
    for action in actions
]
urlpatterns += [
    path(
        "backfill/" + action + "/",
        ContactsAPI.as_view(section="backfill"),
        {"action": action},
    )
    for action in ("preview", "start")
]
