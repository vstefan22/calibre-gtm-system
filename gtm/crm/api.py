from uuid import uuid5

from django.contrib.postgres.search import SearchQuery, SearchVector
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI, page_data
from gtm.clock import now
from gtm.intake import serialize_intake
from gtm.models import Evidence, OutboxAction, WorkItem

from .actions import Conflict, MILESTONES, STATES, activity, deal_command, edit_prospect, execute_once, prospect_command, review_ai
from .apollo import capture_outbound, personalization_preview, queue_personalizations
from .campaigns import ACTIVE_PROSPECT_STATES, attributed_replies, campaign_counts, open_deals, planning_campaign
from .choices import LINKEDIN_STATUSES, NEXT_ACTIONS, normalize_next_action
from .countries import COUNTRY_OPTIONS, filter_country
from .experiments import PRIMARY_METRICS, experiment_results, next_experiment_code
from .forms import ActionForm, ActivityForm, CampaignForm, DealActionForm, DealForm, ExperimentForm, OperationForm, ProspectForm, ReceiptForm
from .importer import import_snapshot
from .models import Activity, Campaign, Deal, Experiment, ImportRow, Prospect
from .offers import qualification_criteria
from .roles import ROLE_OPTIONS, filter_role
from .staging import apply_stage, schedule_stage, snapshot_apollo


def validated(form, data):
    parsed = form(data=data)
    parsed.is_valid(raise_exception=True)
    return dict(parsed.validated_data)


class CRMView(WorkspaceAPI):
    def handle_exception(self, exc):
        if isinstance(exc, (Prospect.DoesNotExist, Deal.DoesNotExist, Activity.DoesNotExist)):
            exc = Http404()
        if isinstance(exc, (ValueError, ValidationError)):
            message = "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            return Response({"detail": message}, status=409 if isinstance(exc, Conflict) else 400)
        return super().handle_exception(exc)


def paged(request, qs, form):
    page = Paginator(qs, 40).get_page(request.query_params.get("page"))
    return {"rows": form(page, many=True, context={"request": request}).data, "page": page_data(page)}


def filtered(qs, params, search_fields, filters, *, search_extra=None):
    term = params.get("q", "").strip()
    if term:
        query = Q()
        for field in search_fields:
            query |= Q(**{f"{field}__icontains": term})
        if search_extra is not None:
            query |= search_extra
        qs = qs.filter(query)
    values = {field: params[key] for key, field in filters.items() if params.get(key)}
    return qs.filter(**values)


def with_latest_note(queryset):
    recent = Activity.objects.filter(prospect_id=OuterRef("pk"), kind="Note added").order_by("-created_at", "-pk")
    return queryset.annotate(latest_note=Subquery(recent.values("notes")[:1]),
                             latest_note_at=Subquery(recent.values("occurred_at")[:1]))


class ProspectsAPI(CRMView):
    def get(self, request):
        params = request.query_params
        term = params.get("q", "").strip()
        evidence = Evidence.objects.filter(company_id=OuterRef("company_id")).annotate(
            search=SearchVector("excerpt", "url", config="simple"),
        ).filter(search=SearchQuery(term, search_type="websearch", config="simple"))
        qs = filtered(with_latest_note(Prospect.objects.select_related("campaign_ref", "experiment", "company")), params,
                      ("company__name", "unresolved_company_name", "website", "contact_name", "email", "notes", "company__domain"),
                      {"status": "status", "campaign": "campaign_ref__name", "next_action": "next_action__iexact", "date": "next_action_date",
                       "experiment": "experiment__code"}, search_extra=Q(Exists(evidence)))
        qs = filter_country(qs, params.get("country"))
        qs = filter_role(qs, params.get("role"))
        qs = qs.select_related("company__assignment__discovery")
        state = params.get("discovery")
        if state == "ready":
            qs = qs.filter(company__assignment__discovery__ready=True)
        elif state in ("0","1","2","3"):
            qs = qs.filter(company__assignment__discovery__selected=int(state))
        elif state:
            qs = qs.filter(company__assignment__discovery__state=state)
        if params.get("active") == "1":
            qs = qs.filter(status__in=ACTIVE_PROSPECT_STATES)
        if params.get("intake") == "1":
            qs = qs.filter(from_company_intake=True)
        sorts = {
            "next_action": NullIf(Lower("next_action"), Value("")),
            "next_action_date": F("next_action_date"),
            "date_added": F("date_added"),
            "status": NullIf(Lower("status"), Value("")),
        }
        order = params.get("sort", "-date_added")
        key = sorts.get(order.removeprefix("-"))
        if key is None:
            order, key = "-date_added", sorts["date_added"]
        sort = key.desc(nulls_last=True) if order.startswith("-") else key.asc(nulls_last=True)
        company_order = Coalesce("company__name", NullIf(F("unresolved_company_name"), Value("")), "website")
        return Response(paged(request, qs.order_by(sort, company_order, "contact_name", "pk"), ProspectForm))

    def post(self, request):
        key = validated(OperationForm, request.data)["key"]
        form = ProspectForm(data=request.data.get("changes", {}), partial=True)
        form.is_valid(raise_exception=True)
        return Response(edit_prospect(None, form.validated_data, key, now(), request.user.get_username()), status=201)


class ProspectAPI(CRMView):
    def get(self, request, pk):
        prospect = get_object_or_404(with_latest_note(Prospect.objects.select_related("company", "contact")), pk=pk)
        tasks = WorkItem.objects.none()
        if prospect.company_id and prospect.contact_id:
            tasks = WorkItem.objects.filter(
                message__enrollment__company_id=prospect.company_id, message__enrollment__slot__contact_id=prospect.contact_id,
            )
        return Response({
            **ProspectForm(prospect).data,
            "message_assignments": list(prospect.message_assignments.exclude(variant=None).exclude(
                variant__campaign__retired=True,
            ).values("channel", "variant_id")),
            "activity": ActivityForm(Activity.objects.filter(prospect=prospect).select_related(
                "campaign_ref", "experiment",
            ).order_by("-date", "-occurred_at")[:30], many=True).data,
            "opportunities": DealForm(Deal.objects.filter(company_id=prospect.company_id).exclude(company_id=None)
                                      .select_related("campaign_ref", "experiment"), many=True).data,
            "task_sync": list(tasks.order_by("-due_at").values("id", "state", "remote_id", "outcome")[:30]),
            "personalization_sync": list(OutboxAction.objects.filter(
                operation="update_contact", payload__prospect=str(pk)
            ).order_by("-created_at").values("id", "state", "attempts", "remote_id", "created_at")[:20]),
        })

    def post(self, request, pk):
        key = validated(OperationForm, request.data)["key"]
        form = ProspectForm(data=request.data.get("changes", {}), partial=True)
        form.is_valid(raise_exception=True)
        return Response(edit_prospect(pk, form.validated_data, key, now(), request.user.get_username(),
                                      connection_sent=request.data.get("connection_sent") is True))


class ProspectActionAPI(CRMView):
    def post(self, request, pk):
        data = validated(ActionForm, request.data)
        key = data.pop("key")
        return Response(prospect_command(pk, data, key, now(), request.user.get_username()))


class InitializeBatchAPI(CRMView):
    @transaction.atomic
    def post(self, request):
        key = validated(OperationForm, request.data)["key"]
        selected = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=100)
        ids = sorted(set(selected.run_validation(request.data.get("ids"))))
        def execute():
            results = [prospect_command(pk, {"action": "initialize"}, uuid5(key, str(pk)), now(),
                                        request.user.get_username()) for pk in ids]
            return {"results": results}
        return Response(execute_once(key, {"ids": list(map(str, ids)), "actor": request.user.get_username()}, execute))


class AIReviewAPI(CRMView):
    def post(self, request):
        key = validated(OperationForm, request.data)["key"]
        pk = serializers.UUIDField(allow_null=True).run_validation(request.data.get("id"))
        return Response(review_ai(pk, request.data.get("company_id"), request.data.get("changes"),
                                  key, now(), request.user.get_username(), apply=request.data.get("apply") is True))


class ActivitiesAPI(CRMView):
    def get(self, request):
        qs = filtered(Activity.objects.select_related("campaign_ref", "experiment", "touch__attempt").order_by("-date", "-occurred_at", "-pk"), request.query_params,
                      ("company_label", "contact_name", "message_text", "notes"),
                      {"start": "date__gte", "end": "date__lte", "channel": "channel", "type": "kind",
                       "response": "response", "campaign": "campaign_ref__name", "experiment": "experiment__code", "group": "test_group",
                       "source": "source", "sync": "sync_status", "company": "company_id", "person": "contact_name__icontains"})
        if request.query_params.get("replies") == "1":
            qs = attributed_replies(qs)
        qs = filter_role(qs, request.query_params.get("role"))
        return Response(paged(request, qs, ActivityForm))


class AmendActivityAPI(CRMView):
    @transaction.atomic
    def post(self, request, pk):
        data = validated(OperationForm, request.data)
        notes = data.get("notes", "")
        if not notes.strip():
            raise ValidationError("An amendment note is required.")
        original = get_object_or_404(Activity, pk=pk)
        def execute():
            event = activity(original.prospect, "Amendment", now(), request.user.get_username(), notes=notes,
                             amendment_of=original, deal=original.deal, company=original.company, company_label=original.company_label,
                             campaign_ref_id=original.campaign_ref_id, experiment_id=original.experiment_id,
                             test_group=original.test_group, variant=original.variant)
            return {"id": str(event.pk)}
        return Response(execute_once(data["key"], {"notes": notes, "activity": str(pk), "actor": request.user.get_username()}, execute))


def last_milestone(deal):
    fields = ("decision_date", "proposal_date", "assessment_sold_date", "fit_completed_date", "qualified_date", "discovery_date")
    return next((getattr(deal, key) for key in fields if getattr(deal, key)), None)


class DealsAPI(CRMView):
    def get(self, request):
        qs = filtered(Deal.objects.select_related("campaign_ref", "experiment").order_by("-qualified_date", "pk"), request.query_params,
                      ("company_label", "champion", "economic_buyer", "problem"),
                      {"stage": "stage", "campaign": "campaign_ref__name", "experiment": "experiment__code"})
        if request.query_params.get("open") == "1":
            qs = open_deals(qs)
        qs = filter_role(qs, request.query_params.get("role"))
        next_prospect = Prospect.objects.filter(company_id=OuterRef("company_id")).exclude(
            next_action="",
        ).order_by("next_action_date", "pk")
        qs = qs.annotate(current_action=Coalesce(NullIf("next_action", Value("")), Subquery(next_prospect.values("next_action")[:1])),
                         current_due=Coalesce("next_action_date", Subquery(next_prospect.values("next_action_date")[:1])))
        page = Paginator(qs, 40).get_page(request.query_params.get("page"))
        rows = []
        for deal in page:
            milestone = last_milestone(deal)
            rows.append({**DealForm(deal).data, "last_milestone": milestone.isoformat() if milestone else None,
                         "next_action": normalize_next_action(deal.current_action or ""),
                         "next_action_date": deal.current_due.isoformat() if deal.current_due else None})
        return Response({"rows": rows, "page": page_data(page)})


class DealAPI(CRMView):
    def get(self, request, pk):
        deal = get_object_or_404(Deal, pk=pk)
        return Response({
            **DealForm(deal).data,
            "history": ActivityForm(Activity.objects.filter(deal=deal).select_related(
                "campaign_ref", "experiment",
            ).order_by("-occurred_at")[:50], many=True).data,
            "next_actions": list(Prospect.objects.filter(company_id=deal.company_id).exclude(company_id=None)
                                 .exclude(next_action="").values("next_action", "next_action_date")[:20]),
        })

    @transaction.atomic
    def post(self, request, pk):
        key = validated(OperationForm, request.data)["key"]
        changes = request.data.get("changes", {})
        notes = request.data.get("notes", "")
        def execute():
            deal = get_object_or_404(Deal.objects.select_for_update(), pk=pk)
            if set(changes) == {"milestone", "date"}:
                allowed = {field for _, field in MILESTONES.values() if field} | {"qualified_date"}
                if changes["milestone"] not in allowed or not str(notes).strip():
                    raise ValidationError("Choose a milestone and include the correction reason.")
                field = changes["milestone"]
                old = getattr(deal, field)
                setattr(deal, field, serializers.DateField(allow_null=True).run_validation(changes["date"]))
                deal.save(update_fields=[field])
                detail = f"{field}: {old} → {getattr(deal, field)}"
            else:
                form = DealForm(deal, data=changes, partial=True)
                form.is_valid(raise_exception=True)
                campaign = form.validated_data.get("campaign_ref")
                if campaign and campaign.pk != deal.campaign_ref_id:
                    planning_campaign(campaign.pk)
                target_campaign = form.validated_data.get("campaign_ref", deal.campaign_ref)
                experiment = form.validated_data.get("experiment", deal.experiment)
                if (experiment and not experiment.campaigns.filter(pk=getattr(target_campaign, "pk", None)).exists()
                        and ("experiment" in form.validated_data or "campaign_ref" in form.validated_data)):
                    if "experiment" in form.validated_data:
                        raise ValidationError("Choose an experiment configured for the opportunity’s offer.")
                    form.validated_data["experiment"] = None
                form.save()
                detail = ", ".join(sorted(form.validated_data))
            activity(None, "Opportunity correction", now(), request.user.get_username(), deal=deal,
                     company=deal.company, company_label=deal.company_label, notes=notes, detail=detail[:240],
                     campaign_ref_id=deal.campaign_ref_id, experiment_id=deal.experiment_id)
            return {"deal": str(deal.pk)}
        return Response(execute_once(key, {"deal": str(pk), "changes": changes, "notes": notes,
                                           "actor": request.user.get_username()}, execute))


class DealActionAPI(CRMView):
    def post(self, request, pk):
        data = validated(DealActionForm, request.data)
        return Response(deal_command(pk, data["action"], data.get("notes", ""), data["key"], now(), request.user.get_username()))


class ExperimentsAPI(CRMView):
    def get(self, request):
        qs = filtered(Experiment.objects.prefetch_related("campaigns").order_by("-enrollment_start", "code"), request.query_params,
                      ("code", "hypothesis"),
                      {"status": "status", "campaign": "campaigns__name", "experiment": "code"})
        return Response(paged(request, qs, ExperimentForm))

    @transaction.atomic
    def post(self, request):
        serialize_intake()
        form = ExperimentForm(data=request.data)
        form.is_valid(raise_exception=True)

        def create():
            form.save(code=next_experiment_code())
            return form.data

        if "key" in request.data:
            key = validated(OperationForm, request.data)["key"]
            payload = {field: value for field, value in request.data.items() if field != "key"}
            result = execute_once(key, {"experiment": payload, "actor": request.user.get_username()}, create)
        else:
            result = create()
        return Response(result, status=201)


class ExperimentAPI(CRMView):
    def get(self, request, pk):
        experiment = get_object_or_404(Experiment, pk=pk)
        return Response({**ExperimentForm(experiment).data, **experiment_results(experiment, now())})

    @transaction.atomic
    def post(self, request, pk):
        serialize_intake()
        experiment = get_object_or_404(Experiment.objects.select_for_update(), pk=pk)
        form = ExperimentForm(experiment, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        form.save(historical_reference=False)
        return Response(form.data)


class CatalogAPI(CRMView):
    def get(self, request):
        return Response({
            "campaigns": CampaignForm(Campaign.objects.order_by("name"), many=True).data,
            "experiments": [
                {"id": item.pk, "code": item.code, "campaigns": [campaign.name for campaign in item.campaigns.all()]}
                for item in Experiment.objects.prefetch_related("campaigns").order_by("code")
            ],
            "countries": COUNTRY_OPTIONS,
            "roles": ROLE_OPTIONS,
            "prospect_statuses": STATES,
            "next_actions": NEXT_ACTIONS,
            "opportunity_stages": list(dict.fromkeys(["Discovery", "Qualified", *(stage for stage, _ in MILESTONES.values())])),
            "linkedin_statuses": LINKEDIN_STATUSES,
            "experiment_statuses": Experiment.Status.values,
            "experiment_primary_metrics": list(PRIMARY_METRICS),
        })


class CampaignsAPI(CRMView):
    def get(self, request):
        active, replies, deals = campaign_counts()
        offers = list(Campaign.objects.order_by("name"))
        rows = CampaignForm(offers, many=True).data
        for offer, row in zip(offers, rows, strict=True):
            row.update(active_companies=active.get(offer.pk, 0), replies=replies.get(offer.pk, 0),
                       open_opportunities=deals.get(offer.pk, 0), criteria=qualification_criteria(offer.built_in_offer))
        return Response(rows)

    @transaction.atomic
    def post(self, request):
        serialize_intake()
        form = CampaignForm(data=request.data)
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data, status=201)


class CampaignAPI(CRMView):
    @transaction.atomic
    def post(self, request, pk):
        serialize_intake()
        campaign = get_object_or_404(Campaign.objects.select_for_update(no_key=True), pk=pk)
        status = serializers.ChoiceField(choices=Campaign.Status.choices).run_validation(request.data.get("status"))
        campaign.status = status
        campaign.save(update_fields=["status"])
        return Response(CampaignForm(campaign).data)


class ImportAPI(CRMView):
    def post(self, request):
        return Response(import_snapshot(request.data.get("data"), apply=request.data.get("apply") is True))


class ApolloImportAPI(CRMView):
    def post(self, request):
        csv_text = serializers.CharField(max_length=250000, trim_whitespace=False).run_validation(request.data.get("csv"))
        campaign = serializers.CharField(max_length=180, allow_blank=True, trim_whitespace=False).run_validation(
            request.data.get("campaign", ""),
        )
        if campaign and not Campaign.objects.filter(name=campaign, status=Campaign.Status.ACTIVE).exists():
            raise ValidationError("Select an Active offer from the CRM catalog.")
        payload = snapshot_apollo(
            csv_text, request.data.get("snapshot"), request.data.get("mapping"),
            has_header=request.data.get("has_header") is not False, campaign=campaign,
        )
        if request.data.get("schedule") is True:
            return Response(schedule_stage(payload, request.user.get_username()))
        if request.data.get("apply") is True:
            return Response(apply_stage(payload, now(), request.user.get_username()))
        return Response(import_snapshot(payload))


class PersonalizationAPI(CRMView):
    def get(self, request, pk):
        prospect = get_object_or_404(Prospect.objects.select_related("company", "contact"), pk=pk)
        return Response(personalization_preview(prospect))


class PersonalizationSyncAPI(CRMView):
    def post(self, request):
        key = validated(OperationForm, request.data)["key"]
        class Selection(serializers.Serializer):
            id = serializers.UUIDField()
            preview_token = serializers.CharField(max_length=64)
        selected = Selection(data=request.data.get("selections"), many=True, min_length=1, max_length=100)
        selected.is_valid(raise_exception=True)
        values = [{"id": str(item["id"]), "preview_token": item["preview_token"]} for item in selected.validated_data]
        if len({item["id"] for item in values}) != len(values):
            raise ValidationError("Remove duplicate selected prospects.")
        return Response(queue_personalizations(values, key, request.user.get_username()))


class ReceiptAPI(CRMView):
    def post(self, request):
        record = capture_outbound(validated(ReceiptForm, request.data), now())
        return Response({"id": str(record.pk), "status": record.status})


class ImportSourceAPI(CRMView):
    def get(self, request, pk):
        rows = ImportRow.objects.filter(record_id=pk).select_related("batch").order_by("batch__created_at")
        return Response(list(rows.values("gid", "row_number", "raw", "issue", "status", "batch__workbook", "batch__snapshot")))
