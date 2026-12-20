from django.db import migrations

def apply(apps,schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute("""
        CREATE FUNCTION mp_audit_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $fn$
        BEGIN RAISE EXCEPTION 'Audit log is append-only'; END;
        $fn$;
    """)
    schema_editor.execute("""
        DO $grant$ BEGIN
          IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'mp_runtime') THEN
            REVOKE UPDATE, DELETE, TRUNCATE ON ops_audit FROM mp_runtime;
          END IF;
        END $grant$;
    """)
    schema_editor.execute("""
        CREATE TRIGGER mp_no_audit_changes BEFORE UPDATE OR DELETE OR TRUNCATE
        ON ops_audit FOR EACH STATEMENT EXECUTE FUNCTION mp_audit_append_only();
    """)

def unapply(apps,schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute("DROP TRIGGER mp_no_audit_changes ON ops_audit;")
    schema_editor.execute("DROP FUNCTION mp_audit_append_only();")

class Migration(migrations.Migration):
    dependencies=[('ops','0001_initial')]
    operations=[migrations.RunPython(apply,unapply)]
