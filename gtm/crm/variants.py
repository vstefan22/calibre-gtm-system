from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from gtm.clock import now

from .actions import activity, execute_once
from .api import CRMView, validated
from .forms import OperationForm
from .models import Campaign, MessageVariant, Prospect, ProspectVariant


class VariantForm(serializers.ModelSerializer):
    campaign = serializers.SlugRelatedField(slug_field="name", queryset=Campaign.objects.all(), allow_null=True, required=False)
    copy = serializers.CharField(max_length=10000)

    class Meta:
        model = MessageVariant
        fields = ("id", "name", "channel", "campaign", "copy")


class AssignmentForm(OperationForm):
    variant = serializers.UUIDField(allow_null=True)
    channel = serializers.ChoiceField(choices=MessageVariant.Channel)


AVAILABLE_VARIANTS = MessageVariant.objects.exclude(campaign__retired=True)


class VariantsAPI(CRMView):
    def get(self, request):
        variants = AVAILABLE_VARIANTS.select_related("campaign").annotate(
            assigned=Count("lead_assignments", distinct=True),
            touches=Count("activity", filter=Q(activity__kind__iexact="outbound touch"), distinct=True),
            replies=Count("activity", filter=Q(activity__kind__in=["Reply", "Reply Received"]), distinct=True),
        ).order_by("name")
        return Response([{**VariantForm(item).data, "assigned": item.assigned, "touches": item.touches,
                          "replies": item.replies} for item in variants])

    def post(self, request):
        try:
            with transaction.atomic():
                item = MessageVariant.objects.create(**validated(VariantForm, request.data))
        except IntegrityError:
            raise serializers.ValidationError("Choose a unique message variant name.") from None
        return Response(VariantForm(item).data, status=201)


@transaction.atomic
def assign_message_variant(prospect_id, data, actor, at):
    def apply():
        prospect = get_object_or_404(Prospect.objects.select_for_update(), pk=prospect_id)
        variant_id, channel = data["variant"], data["channel"]
        variant = get_object_or_404(AVAILABLE_VARIANTS, pk=variant_id) if variant_id else None
        if variant and (
            variant.channel != channel or (variant.campaign_id and variant.campaign_id != prospect.campaign_ref_id)
        ):
            raise serializers.ValidationError("Choose a variant for this channel and lead offer.")
        previous = prospect.message_assignments.filter(channel=channel).select_related("variant").first()
        if variant_id != (previous.variant_id if previous else None):
            ProspectVariant.objects.update_or_create(
                prospect=prospect, channel=channel, defaults={"variant": variant, "assigned_at": at},
            )
            previous_name = previous.variant.name if previous and previous.variant else "Unassigned"
            activity(prospect, "Message variant assigned", at, actor, channel=channel,
                     notes=f'{previous_name} → {variant.name if variant else "Unassigned"}')
        return {"variant": str(variant_id) if variant_id else None}

    return execute_once(data["key"], {"variant": str(data["variant"]), "channel": data["channel"],
                                      "lead": str(prospect_id), "actor": actor}, apply)


class VariantAssignmentAPI(CRMView):
    def post(self, request, pk):
        data = validated(AssignmentForm, request.data)
        return Response(assign_message_variant(pk, data, request.user.get_username(), now()))
