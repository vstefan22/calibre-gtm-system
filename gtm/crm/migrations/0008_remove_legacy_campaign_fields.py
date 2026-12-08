from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("crm", "0007_link_campaign_records")]

    operations = [
        migrations.RemoveField("prospect", "campaign"),
        migrations.RemoveField("prospect", "test"),
        migrations.RemoveField("activity", "campaign"),
        migrations.RemoveField("activity", "test"),
        migrations.RemoveField("deal", "campaign"),
        migrations.RemoveField("experiment", "eligible_campaigns"),
    ]
