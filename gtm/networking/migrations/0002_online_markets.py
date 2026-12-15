from django.db import migrations

PREVIOUS = ["US", "UK", "Canada", "Australia"]
MARKETS = ["Netherlands", "Bosnia and Herzegovina", "Serbia", "Croatia"]


def expand_online_markets(apps, schema_editor):
    settings = apps.get_model("networking", "NetworkingSettings")
    settings.objects.filter(markets=PREVIOUS).update(markets=PREVIOUS + MARKETS)


class Migration(migrations.Migration):
    dependencies = [("networking", "0001_initial")]
    operations = [migrations.RunPython(expand_online_markets, migrations.RunPython.noop)]
