from uuid import uuid4

from django.db import transaction
from django.shortcuts import get_object_or_404

from gtm.crm.models import Campaign, Experiment

from .config import DialerError, profile
from .context import PREVIEW_OPENER, PREVIEW_SCRIPT, current_script
from .models import CallScript


def preview_access(operator):
    if profile(operator)[0] != "simulation":
        raise DialerError("Opener editing is available in the synthetic preview.")


def opener_settings(campaign, scope):
    script = current_script(scope, campaign, "simulation")
    return {
        "campaign": campaign.name, "version": script.version if script else None,
        "opener": script.opener if script else PREVIEW_OPENER,
        "script": script.script if script else PREVIEW_SCRIPT,
        "experiment": script.experiment_id if script else None,
        "experiments": list(Experiment.objects.filter(
            campaigns=campaign, dialer_only=True, historical_reference=False,
        ).order_by("code").values("id", "code", "status")),
    }


@transaction.atomic
def update_opener(campaign_id, scope, data):
    campaign = get_object_or_404(Campaign.objects.select_for_update(no_key=True), pk=campaign_id)
    current = current_script(scope, campaign, "simulation")
    experiment_id = data["experiment"]
    if current and (current.opener, current.script, current.experiment_id) == (data["opener"], data["script"], experiment_id):
        return opener_settings(campaign, scope)
    if data["version"] != (current.version if current else None):
        raise DialerError("This opener changed. Reload the campaign before saving.")
    if experiment_id:
        experiment = Experiment.objects.select_for_update().filter(pk=experiment_id, dialer_only=True, historical_reference=False).first()
        if not experiment or not experiment.campaigns.filter(pk=campaign.pk).exists():
            raise DialerError("Choose a call opener test configured for this campaign.")
    if current and current.preview_only:
        CallScript.objects.filter(pk=current.pk).update(enabled=False)
    CallScript.objects.create(
        campaign=campaign, scope=scope, preview_only=True, version="preview-" + uuid4().hex,
        opener=data["opener"], script=data["script"], experiment_id=experiment_id, enabled=True,
    )
    return opener_settings(campaign, scope)
