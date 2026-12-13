"""Heal a database that has a leftover `must_change_password` column on the users table.

The User model has no such field (only DeliveryPartner has one), but a local MySQL database that once ran another
version of the project can still carry the column as NOT NULL with no default. Django then cannot insert any new
user and MySQL answers: "Field 'must_change_password' doesn't have a default value".

This migration drops that one column only when it exists. On a clean database (and on PostgreSQL/Neon, where the
column never existed) it does nothing. It uses plain ALTER TABLE ... DROP COLUMN, which MySQL and PostgreSQL both accept.
"""
from django.db import migrations

TABLE = "users_user"
COLUMN = "must_change_password"


def drop_stray_column(apps, schema_editor):
    connection = schema_editor.connection
    if TABLE not in connection.introspection.table_names():
        return
    with connection.cursor() as cursor:
        columns = [col.name for col in connection.introspection.get_table_description(cursor, TABLE)]
    if COLUMN not in columns:
        return
    schema_editor.execute(
        "ALTER TABLE %s DROP COLUMN %s" % (schema_editor.quote_name(TABLE), schema_editor.quote_name(COLUMN))
    )


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0008_pendingregistration"),
    ]

    operations = [
        # atomic=False: MySQL cannot roll back DDL, so Django forbids running ALTER TABLE inside a transaction there.
        migrations.RunPython(drop_stray_column, migrations.RunPython.noop, atomic=False),
    ]
