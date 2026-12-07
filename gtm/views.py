from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib.auth.decorators import login_required
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .clock import now
from .eligibility import campaign_reason, work_reason
from .intake import VERSION, latest_screen, preview_route
from .models import Company, FeedCoverage, Offer, OfferAssignment, OutboxAction, TouchEvent, WorkItem
from .workspace import CALL_OUTCOMES, LINKEDIN_OUTCOMES, OUTCOMES, action_key, outcome, start

TASKS = WorkItem.objects.select_related(
    "message__enrollment__company", "message__enrollment__assignment__screening__evidence",
    "message__enrollment__slot__contact",
)


def row_context(item, at, notice=""):
    enrollment = item.message.enrollment
    contact = enrollment.slot.contact
    allowed = CALL_OUTCOMES if item.channel == "call" else LINKEDIN_OUTCOMES
    reason = item.reason
    if item.state in (WorkItem.State.PENDING, WorkItem.State.READY):
        reason = reason or work_reason(item, at, require_window=True)
    try:
        local_due = item.due_at.astimezone(ZoneInfo(contact.timezone))
    except (ValueError, ZoneInfoNotFoundError):
        local_due = None
    return {
        "item": item, "enrollment": enrollment, "contact": contact, "reason": reason, "notice": notice,
        "local_due": local_due, "start_key": action_key(item, "start"), "outcome_key": action_key(item, "outcome"),
        "outcomes": [(key, label) for key, label in OUTCOMES.items() if key in allowed],
    }


@login_required
def today(request):
    at = now()
    selected = request.GET.get("show", "calls")
    calls = TASKS.filter(channel="call")
    states = {
        "calls": calls.exclude(state__in=["held", "done"]),
        "linkedin": TASKS.filter(channel="linkedin").exclude(state__in=["held", "done"]),
        "held": TASKS.filter(state="held"),
        "done": TASKS.filter(state="done"),
    }
    replies = TouchEvent.objects.filter(kind__in=["reply", "ambiguous_reply", "opt_out", "ooo"]).select_related(
        "company", "contact",
    ).order_by("-occurred_at")[:30]
    page = Paginator(states.get(selected, states["calls"]).order_by("due_at", "pk"), 25).get_page(request.GET.get("page"))
    rows = [row_context(item, at) for item in page]
    context = {
        "section": "today", "selected": selected, "page": page, "rows": rows, "at": at, "replies": replies,
        "queued": calls.filter(state__in=["ready", "started"]).count(), "held": states["held"].count(),
        "completed": calls.filter(state="done", completed_at__date=timezone.localtime(at).date()).count(),
    }
    template = "gtm/summary.html" if request.GET.get("fragment") == "summary" else "gtm/today.html"
    return render(request, template, context)



@login_required
def pipeline(request):
    companies = Company.objects.all().order_by("name", "pk")
    term = request.GET.get("q", "").strip()
    if term:
        query = SearchQuery(term, search_type="websearch", config="simple")
        companies = companies.annotate(
            search=SearchVector("name", "domain", "evidence__excerpt", "evidence__url", config="simple"),
        ).filter(search=query).distinct()
    page = Paginator(companies, 30).get_page(request.GET.get("page"))
    for company in page:
        company.latest = latest_screen(company)
        assignment = getattr(company, "assignment", None)
        company.readiness = campaign_reason(company, assignment, now()) if assignment else "Opening offer pending"
    return render(request, "gtm/pipeline.html", {"section": "pipeline", "page": page, "term": term})


@login_required
def company_detail(request, company_id):
    company = get_object_or_404(Company, pk=company_id)
    screening = latest_screen(company)
    assignment = getattr(company, "assignment", None)
    if assignment:
        routing = assignment.reason
        readiness = campaign_reason(company, assignment, now())
    elif screening:
        options = preview_route(screening)
        if options == [Offer.FIT, Offer.PREBUILT]:
            routing = "Waiting for a second dual-qualified company"
        elif screening.evidence.facts.get("formal_bid"):
            routing = "Use the buyer’s formal submission route"
        elif len(options) > 1:
            routing = "Opening offer requires an operator decision"
        else:
            routing = "No opening offer released. See screening history."
        readiness = ""
    else:
        routing, readiness = "Screening pending", ""
    screens = company.screenings.select_related("evidence__source_run").order_by("-created_at")
    labels = dict(Offer.choices)
    return render(request, "gtm/company.html", {
        "section": "pipeline", "company": company, "assignment": assignment, "routing": routing, "current_version": VERSION,
        "readiness": readiness, "roster": company.roster.select_related("contact").order_by("rank"),
        "screens": [(entry, [(labels[offer], result) for offer, result in entry.results.items()]) for entry in screens],
        "events": company.events.select_related("contact").order_by("-occurred_at")[:20],
    })


@login_required
def operations(request):
    return render(request, "gtm/operations.html", {
        "section": "operations", "coverage": FeedCoverage.objects.order_by("feed"),
        "uncertain": OutboxAction.objects.filter(state="uncertain").select_related("enrollment__company"),
        "paused": OutboxAction.objects.filter(state__in=["uncertain", "queued", "dispatching"], operation__in=["stop", "skip"])
        .select_related("enrollment__company"),
        "offer_totals": [
            (offer.label, OfferAssignment.objects.filter(offer=offer, pair__isnull=False).count())
            for offer in (Offer.FIT, Offer.PREBUILT)
        ],
    })


@login_required
@require_POST
def work_action(request, item_id, action):
    key = request.POST.get("key", "")
    at = now()
    try:
        if action == "start":
            item, notice = start(item_id, key, at)
        elif action == "outcome":
            requested_at = None
            if value := request.POST.get("requested_at"):
                try:
                    requested_at = timezone.make_aware(datetime.fromisoformat(value))
                except (ValueError, TypeError):
                    return render(request, "gtm/invalid.html", status=400)
            item, notice = outcome(item_id, key, request.POST.get("outcome"), at, requested_at)
        else:
            raise Http404
    except WorkItem.DoesNotExist as exc:
        raise Http404 from exc
    if request.headers.get("HX-Request") == "true":
        response = render(
            request, "gtm/work_row.html", row_context(TASKS.get(pk=item.pk), at, notice),
            status=409 if notice else 200,
        )
        if action == "outcome" and not notice:
            response["HX-Trigger"] = "workChanged"
        return response
    if notice or action == "start":
        return render(
            request, "gtm/single_work.html", {"row": row_context(TASKS.get(pk=item.pk), at, notice)},
            status=409 if notice else 200,
        )
    return redirect("/?show=done")
