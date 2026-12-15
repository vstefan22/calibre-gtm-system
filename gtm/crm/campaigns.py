from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.db.models.functions import Lower, Trim

from .models import Activity, Campaign, Deal, Prospect

ACTIVE_PROSPECT_STATES = ("New", "Active Outreach", "Engaged")
REPLY_KINDS = ("reply", "reply received")
CLOSED_STAGES = ("Closed Won", "Closed Lost")


def active_campaign(campaign_id):
    campaign = Campaign.objects.select_for_update(no_key=True).get(pk=campaign_id)
    if campaign.status != Campaign.Status.ACTIVE:
        raise ValidationError(f'Campaign "{campaign.name}" must be Active for new assignments.')
    return campaign


def planning_campaign(campaign_id):
    campaign = Campaign.objects.select_for_update(no_key=True).get(pk=campaign_id)
    if campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PREPARATION}:
        raise ValidationError(f'Campaign "{campaign.name}" must be Active or In preparation for assignment.')
    return campaign


def attributed_replies(queryset):
    return queryset.alias(reply_kind=Lower(Trim("kind"))).filter(reply_kind__in=REPLY_KINDS)


def open_deals(queryset):
    return queryset.exclude(stage__in=(*CLOSED_STAGES, ""))


def campaign_counts():
    prospects = Prospect.objects.filter(
        campaign_ref__isnull=False, status__in=ACTIVE_PROSPECT_STATES,
    ).alias(normalized_label=Lower(Trim("unresolved_company_name"))).values("campaign_ref_id").annotate(
        linked=Count("company_id", distinct=True),
        unlinked=Count("normalized_label", distinct=True, filter=Q(company_id=None) & ~Q(normalized_label="")),
    ).values_list("campaign_ref_id", "linked", "unlinked")
    active = {campaign: linked + unlinked for campaign, linked, unlinked in prospects}
    replies = dict(attributed_replies(Activity.objects.exclude(campaign_ref=None)).values(
        "campaign_ref_id",
    ).annotate(total=Count("pk")).values_list("campaign_ref_id", "total"))
    deals = dict(open_deals(Deal.objects.exclude(campaign_ref=None)).values(
        "campaign_ref_id",
    ).annotate(total=Count("pk")).values_list("campaign_ref_id", "total"))
    return active, replies, deals
