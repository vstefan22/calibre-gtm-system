from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("saas", "0008_release_sales_filter_matches")]
    operations = [
        migrations.AddField(
            model_name="intakerun",
            name="scheduled_pages_at_takeover",
            field=models.PositiveIntegerField(null=True),
        ),
    ]
