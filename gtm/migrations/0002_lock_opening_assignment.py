from django.db import migrations

SQL = """
CREATE FUNCTION gtm_protect_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Opening offer assignments are immutable';
END;
$$;
CREATE TRIGGER protect_opening_assignment
BEFORE UPDATE OR DELETE ON gtm_offerassignment
FOR EACH ROW EXECUTE FUNCTION gtm_protect_assignment();
"""

REVERSE_SQL = """
DROP TRIGGER protect_opening_assignment ON gtm_offerassignment;
DROP FUNCTION gtm_protect_assignment();
"""


class Migration(migrations.Migration):
    dependencies = [("gtm", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE_SQL)]
