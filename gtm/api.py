from django.contrib.auth import authenticate, login, logout
from django.http import Http404
from django.contrib.postgres.search import SearchQuery, SearchVector
from django.core.paginator import Paginator
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .clock import now
from .eligibility import campaign_reason
from .intake import latest_screen, preview_route
from .models import Company, FeedCoverage, Offer, OfferAssignment, OutboxAction, TouchEvent, WorkItem
from .serializers import (
    ActionSerializer, CompanySummarySerializer, CredentialsSerializer, FeedSerializer, OutcomeSerializer,
    RosterSerializer, ScreeningSerializer, StartSerializer, TouchEventSerializer, WorkItemSerializer,
)
from .workspace import outcome, start

TASKS = WorkItem.objects.select_related(
    "message__enrollment__company", "message__enrollment__assignment__screening__evidence",
    "message__enrollment__slot__contact",
)


@method_decorator(never_cache, name="dispatch")
class WorkspaceAPI(APIView):
    pass


@method_decorator(csrf_protect, name="dispatch")
class SessionAPI(WorkspaceAPI):
    permission_classes = [AllowAny]

    @staticmethod
    def session(request):
        return Response({
            "authenticated": request.user.is_authenticated,
            "csrf_token": get_token(request),
        })

    def get(self, request):
        return self.session(request)

    def post(self, request):
        form = CredentialsSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        user = authenticate(request, **form.validated_data)
        if user is None:
            return Response({"detail": "Enter a correct username and password."}, status=400)
        login(request, user)
        return self.session(request)

    def delete(self, request):
        logout(request)
        return self.session(request)


def page_data(page):
    return {"number": page.number, "pages": page.paginator.num_pages, "count": page.paginator.count}


def summary(at):
    calls = WorkItem.objects.filter(channel="call")
    return {
        "queued": calls.filter(state__in=["ready", "started"]).count(),
        "held": WorkItem.objects.filter(state="held").count(),
        "completed": calls.filter(state="done", completed_at__date=timezone.localtime(at).date()).count(),
        "target": 50,
    }


class TodayAPI(WorkspaceAPI):
    def get(self, request):
        at = now()
        selected = request.query_params.get("show", "calls")
        states = {
            "calls": TASKS.filter(channel="call").exclude(state__in=["held", "done"]),
            "linkedin": TASKS.filter(channel="linkedin").exclude(state__in=["held", "done"]),
            "held": TASKS.filter(state="held"),
            "done": TASKS.filter(state="done"),
        }
        selected = selected if selected in (*states, "replies") else "calls"
        response = {"at": at.isoformat(), "selected": selected, "summary": summary(at)}
        if selected == "replies":
            replies = TouchEvent.objects.filter(kind__in=["reply", "ambiguous_reply", "opt_out", "ooo"]).select_related(
                "company", "contact",
            ).order_by("-occurred_at")[:30]
            return Response({**response, "replies": TouchEventSerializer(replies, many=True).data, "work": [], "page": None})
        page = Paginator(states[selected].order_by("due_at", "pk"), 25).get_page(request.query_params.get("page"))
        return Response({
            **response, "page": page_data(page), "replies": [],
            "work": WorkItemSerializer(page, many=True, context={"at": at}).data,
        })


class WorkDetailAPI(WorkspaceAPI):
    def get(self, request, item_id):
        item = get_object_or_404(TASKS, pk=item_id)
        return Response(WorkItemSerializer(item, context={"at": now()}).data)


class WorkActionAPI(WorkspaceAPI):
    action = None

    def post(self, request, item_id):
        at = now()
        form_class = StartSerializer if self.action == "start" else OutcomeSerializer
        form = form_class(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        try:
            if self.action == "start":
                item, notice = start(item_id, data["key"], at)
            else:
                item, notice = outcome(item_id, data["key"], data["outcome"], at, data.get("requested_at"))
        except WorkItem.DoesNotExist as exc:
            raise Http404 from exc
        return Response(
            {
                "work": WorkItemSerializer(TASKS.get(pk=item.pk), context={"at": at}).data,
                "notice": notice, "summary": summary(at),
            },
            status=409 if notice else 200,
        )


class PipelineAPI(WorkspaceAPI):
    def get(self, request):
        companies = Company.objects.select_related("assignment").order_by("name", "pk")
        term = request.query_params.get("q", "").strip()
        if term:
            query = SearchQuery(term, search_type="websearch", config="simple")
            companies = companies.annotate(
                search=SearchVector("name", "domain", "evidence__excerpt", "evidence__url", config="simple"),
            ).filter(search=query).distinct()
        page = Paginator(companies, 30).get_page(request.query_params.get("page"))
        at = now()
        for company in page:
            assignment = getattr(company, "assignment", None)
            company.readiness = campaign_reason(company, assignment, at) if assignment else "Opening offer pending"
        return Response({"companies": CompanySummarySerializer(page, many=True).data, "page": page_data(page), "term": term})


class CompanyAPI(WorkspaceAPI):
    def get(self, request, company_id):
        company = get_object_or_404(Company.objects.select_related("assignment"), pk=company_id)
        screening = latest_screen(company)
        assignment = getattr(company, "assignment", None)
        company.readiness = campaign_reason(company, assignment, now()) if assignment else ""
        routing = self.routing(assignment, screening)
        screens = company.screenings.select_related("evidence__source_run").order_by("-created_at")
        events = company.events.select_related("contact", "company").order_by("-occurred_at")[:20]
        return Response({
            **CompanySummarySerializer(company).data, "routing": routing,
            "roster": RosterSerializer(company.roster.select_related("contact").order_by("rank"), many=True).data,
            "screens": ScreeningSerializer(screens, many=True).data,
            "events": TouchEventSerializer(events, many=True).data,
        })

    @staticmethod
    def routing(assignment, screening):
        if assignment:
            return assignment.reason
        if not screening:
            return "Screening pending"
        options = preview_route(screening)
        if options == [Offer.FIT, Offer.PREBUILT]:
            return "Waiting for a second dual-qualified company"
        if screening.evidence.facts.get("formal_bid"):
            return "Use the buyer’s formal submission route"
        if len(options) > 1:
            return "Opening offer requires an operator decision"
        return "No opening offer released. See screening history."


class OperationsAPI(WorkspaceAPI):
    def get(self, request):
        actions = OutboxAction.objects.select_related("enrollment__company")
        return Response({
            "coverage": FeedSerializer(FeedCoverage.objects.order_by("feed"), many=True).data,
            "uncertain": ActionSerializer(actions.filter(state="uncertain"), many=True).data,
            "paused": ActionSerializer(actions.filter(
                state__in=["uncertain", "queued", "dispatching"], operation__in=["stop", "skip"],
            ), many=True).data,
            "offer_totals": [
                {"label": offer.label, "count": OfferAssignment.objects.filter(offer=offer, pair__isnull=False).count()}
                for offer in (Offer.FIT, Offer.PREBUILT)
            ],
        })
