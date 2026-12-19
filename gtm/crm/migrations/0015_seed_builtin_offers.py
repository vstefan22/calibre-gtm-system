from django.db import migrations, models


OFFERS = [
    ("fit", "Free Fit Check"),
    ("prebuilt", "Prebuilt shortlist"),
    ("adobe", "Adobe Commerce migration"),
    ("drupal", "Drupal 7 migration"),
    ("rescue", "Software Rescue"),
]


def seed_offers(apps, schema_editor):
    catalog = apps.get_model("crm", "Campaign").objects.using(schema_editor.connection.alias)
    for code, name in OFFERS:
        row = (catalog.filter(name=name).first()
               or catalog.filter(name__iexact=name).order_by("created_at", "pk").first())
        if row:
            catalog.filter(pk=row.pk).update(built_in_offer=code)
        else:
            catalog.create(name=name, built_in_offer=code, status="in_preparation")


class Migration(migrations.Migration):

    dependencies = [("crm", "0014_deal_next_action_deal_next_action_date_and_more")]

    operations = [
        migrations.AddField(
            model_name="campaign",
            name="built_in_offer",
            field=models.CharField(choices=OFFERS, editable=False, max_length=12, null=True, unique=True),
        ),
        migrations.RunPython(seed_offers, migrations.RunPython.noop),
    ]
