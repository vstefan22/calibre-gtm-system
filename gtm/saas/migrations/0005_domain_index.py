from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("crm", "0015_seed_builtin_offers"), ("saas", "0004_screening_batches")]
    operations = [
        migrations.RunSQL(
            r"""CREATE INDEX saas_crm_domain ON crm_prospect
            (lower(regexp_replace(website, '^(https?://)?(www\.)?([^:/?#]+).*$', '\3','i')))""",
            "DROP INDEX saas_crm_domain",
        ),
        migrations.RunSQL(
            "UPDATE saas_candidate SET sync_state='confirmed' WHERE synced_at IS NOT NULL", migrations.RunSQL.noop
        ),
    ]
