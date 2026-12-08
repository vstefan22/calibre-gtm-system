from django.db import migrations


def connect(apps, schema_editor):
    Campaign = apps.get_model("crm", "Campaign")
    Experiment = apps.get_model("crm", "Experiment")
    records = [apps.get_model("crm", name) for name in ("Prospect", "Activity", "Deal")]
    campaigns = {}
    experiments = dict(Experiment.objects.values_list("code", "pk"))

    def campaign(name):
        if not name:
            return None
        if name not in campaigns:
            campaigns[name] = Campaign.objects.get_or_create(name=name)[0].pk
        return campaigns[name]

    def experiment(code):
        if not code:
            return None
        if code not in experiments:
            experiments[code] = Experiment.objects.create(code=code, historical_reference=True).pk
        return experiments[code]

    for definition in Experiment.objects.all().iterator():
        definition.campaigns.add(*(campaign(name) for name in definition.eligible_campaigns if name))
    for model in records:
        has_test = model._meta.model_name != "deal"
        pending = []
        for record in model.objects.all().iterator():
            record.campaign_ref_id = campaign(record.campaign)
            if has_test:
                record.experiment_id = experiment(record.test)
            pending.append(record)
            if len(pending) == 500:
                model.objects.bulk_update(pending, ["campaign_ref", "experiment"])
                pending.clear()
        if pending:
            model.objects.bulk_update(pending, ["campaign_ref", "experiment"])
    Activity, Deal = records[1:]
    conversions = {}
    for deal_id, experiment_id in Activity.objects.filter(
        kind="Converted to Opportunity", deal__isnull=False,
    ).values_list("deal_id", "experiment_id").iterator():
        conversions.setdefault(deal_id, set()).add(experiment_id)
    for deal_id, experiment_ids in conversions.items():
        if len(experiment_ids) == 1 and None not in experiment_ids:
            Deal.objects.filter(pk=deal_id).update(experiment_id=next(iter(experiment_ids)))


def restore(apps, schema_editor):
    Experiment = apps.get_model("crm", "Experiment")
    for definition in Experiment.objects.prefetch_related("campaigns").iterator(chunk_size=500):
        definition.eligible_campaigns = [campaign.name for campaign in definition.campaigns.all()]
        definition.save(update_fields=["eligible_campaigns"])
    for name in ("Prospect", "Activity", "Deal"):
        Model = apps.get_model("crm", name)
        for record in Model.objects.select_related("campaign_ref", "experiment").iterator():
            record.campaign = record.campaign_ref.name if record.campaign_ref_id else ""
            fields = ["campaign"]
            if name != "Deal":
                record.test = record.experiment.code if record.experiment_id else ""
                fields.append("test")
            record.save(update_fields=fields)


class Migration(migrations.Migration):
    dependencies = [("crm", "0006_campaign_catalog")]

    operations = [migrations.RunPython(connect, restore)]
