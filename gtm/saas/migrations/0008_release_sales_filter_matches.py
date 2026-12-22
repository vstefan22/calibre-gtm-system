from django.db import migrations


def release_sales_filter_matches(apps, schema_editor):
    companies = apps.get_model("saas", "ApolloCompany")
    companies.objects.using(schema_editor.connection.alias).filter(
        state="held",
        reason="Missing Sales department headcount evidence",
        page__offer="fit",
        page__problem="",
        page__filters__contains={"organization_department_or_subdepartment_counts[master_sales][min]": 50},
    ).update(state="waiting", reason="", processed_run=None)


class Migration(migrations.Migration):
    dependencies = [("saas", "0007_discovery_receipts")]
    operations = [migrations.RunPython(release_sales_filter_matches, migrations.RunPython.noop)]
