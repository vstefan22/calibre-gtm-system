from uuid import UUID, uuid5

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI, page_data
from gtm.clock import now
from gtm.models import OutboxAction, WorkItem

from .actions import Conflict, MILESTONES, activity, deal_command, edit_prospect, execute_once, prospect_command, review_ai
from .apollo import capture_outbound, personalization_preview, queue_personalizations
from .experiments import experiment_results
from .forms import ActionForm, ActivityForm, DealActionForm, DealForm, ExperimentForm, OperationForm, ProspectForm, ReceiptForm
from .importer import import_snapshot
from .metrics import last_milestone, metrics
from .models import Activity, Deal, Experiment, ImportRow, Prospect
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
    return {"rows": form(page, many=True).data, "page": page_data(page)}


def filtered(qs, params, search_fields, filters):
    term = params.get("q", "").strip()
    if term:
        query = Q()
        for field in search_fields:
            query |= Q(**{f"{field}__icontains": term})
        qs = qs.filter(query)
    values = {field: params[key] for key, field in filters.items() if params.get(key)}
    return qs.filter(**values)


class ProspectsAPI(CRMView):
    def get(self, request):
        qs = filtered(Prospect.objects.order_by("company_label", "contact_name", "pk"), request.query_params,
                      ("company_label", "contact_name", "email", "notes"),
                      {"status": "status", "campaign": "campaign", "next_action": "next_action", "date": "next_action_date",
                       "role": "buyer_role", "experiment": "test", "country": "country"})
        return Response(paged(request, qs, ProspectForm))

    def post(self, request):
        key = validated(OperationForm, request.data)["key"]
        form = ProspectForm(data=request.data.get("changes", {}), partial=True)
        form.is_valid(raise_exception=True)
        return Response(edit_prospect(None, form.validated_data, key, now(), request.user.get_username()), status=201)


class ProspectAPI(CRMView):
    def get(self, request, pk):
        prospect = get_object_or_404(Prospect.objects.select_related("company", "contact"), pk=pk)
        tasks = WorkItem.objects.none()
        if prospect.company_id and prospect.contact_id:
            tasks = WorkItem.objects.filter(
                message__enrollment__company_id=prospect.company_id, message__enrollment__slot__contact_id=prospect.contact_id,
            )
        return Response({
            **ProspectForm(prospect).data,
            "activity": ActivityForm(Activity.objects.filter(prospect=prospect).order_by("-date", "-occurred_at")[:30], many=True).data,
            "opportunities": DealForm(Deal.objects.filter(company=prospect.company) if prospect.company_id else Deal.objects.none(), many=True).data,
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
        qs = filtered(Activity.objects.order_by("-date", "-occurred_at", "-pk"), request.query_params,
                      ("company_label", "contact_name", "message_text", "notes"),
                      {"start": "date__gte", "end": "date__lte", "channel": "channel", "type": "kind",
                       "response": "response", "campaign": "campaign", "experiment": "test", "group": "test_group",
                       "source": "source", "sync": "sync_status", "company": "company_id", "person": "contact_name__icontains"})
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
                             amendment_of=original, deal=original.deal, company=original.company, company_label=original.company_label)
            return {"id": str(event.pk)}
        return Response(execute_once(data["key"], {"notes": notes, "activity": str(pk), "actor": request.user.get_username()}, execute))


class DealsAPI(CRMView):
    def get(self, request):
        qs = filtered(Deal.objects.order_by("-qualified_date", "pk"), request.query_params,
                      ("company_label", "champion", "economic_buyer", "problem"), {"stage": "stage"})
        next_prospect = Prospect.objects.filter(company_id=OuterRef("company_id")).exclude(
            next_action="",
        ).order_by("next_action_date", "pk")
        qs = qs.annotate(current_action=Subquery(next_prospect.values("next_action")[:1]),
                         current_due=Subquery(next_prospect.values("next_action_date")[:1]))
        page = Paginator(qs, 40).get_page(request.query_params.get("page"))
        rows = []
        for deal in page:
            milestone = last_milestone(deal)
            rows.append({**DealForm(deal).data, "last_milestone": milestone.isoformat() if milestone else None,
                         "next_action": deal.current_action,
                         "next_action_date": deal.current_due.isoformat() if deal.current_due else None})
        return Response({"rows": rows, "page": page_data(page)})


class DealAPI(CRMView):
    def get(self, request, pk):
        deal = get_object_or_404(Deal, pk=pk)
        return Response({
            **DealForm(deal).data,
            "history": ActivityForm(Activity.objects.filter(deal=deal).order_by("-occurred_at")[:50], many=True).data,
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
                form.save()
                detail = ", ".join(sorted(form.validated_data))
            activity(None, "Opportunity correction", now(), request.user.get_username(), deal=deal,
                     company=deal.company, company_label=deal.company_label, notes=notes, detail=detail[:240])
            return {"deal": str(deal.pk)}
        return Response(execute_once(key, {"deal": str(pk), "changes": changes, "notes": notes,
                                           "actor": request.user.get_username()}, execute))


class DealActionAPI(CRMView):
    def post(self, request, pk):
        data = validated(DealActionForm, request.data)
        return Response(deal_command(pk, data["action"], data.get("notes", ""), data["key"], now(), request.user.get_username()))


class ExperimentsAPI(CRMView):
    def get(self, request):
        qs = filtered(Experiment.objects.order_by("-enrollment_start", "code"), request.query_params,
                      ("code", "hypothesis", "eligibility_text"), {"status": "status"})
        return Response(paged(request, qs, ExperimentForm))

    @transaction.atomic
    def post(self, request):
        form = ExperimentForm(data=request.data)
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data, status=201)


class ExperimentAPI(CRMView):
    def get(self, request, pk):
        experiment = get_object_or_404(Experiment, pk=pk)
        return Response({**ExperimentForm(experiment).data, **experiment_results(experiment, now())})

    @transaction.atomic
    def post(self, request, pk):
        experiment = get_object_or_404(Experiment.objects.select_for_update(), pk=pk)
        form = ExperimentForm(experiment, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data)


class MetricsAPI(CRMView):
    def get(self, request):
        params = dict(request.query_params.items())
        for field in ("start", "end"):
            if params.get(field):
                params[field] = serializers.DateField().run_validation(params[field])
            else:
                params.pop(field, None)
        if "start" in params and "end" in params and params["start"] > params["end"]:
            raise ValidationError("Start must be on or before end.")
        return Response(metrics(now(), params))


class ImportAPI(CRMView):
    def post(self, request):
        return Response(import_snapshot(request.data.get("data"), apply=request.data.get("apply") is True))


class ApolloImportAPI(CRMView):
    def post(self, request):
        csv_text = serializers.CharField(max_length=250000, trim_whitespace=False).run_validation(request.data.get("csv"))
        payload = snapshot_apollo(
            csv_text, request.data.get("snapshot"), request.data.get("mapping"),
            has_header=request.data.get("has_header") is not False,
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
