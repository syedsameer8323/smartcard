"""Row-locking helper that behaves the same on MySQL (local) and PostgreSQL (Neon / Render).

PostgreSQL refuses `SELECT ... FOR UPDATE` when the query has an outer join, and Django turns
`select_related()` on a nullable foreign key (OrderItem.product, OrderItem.seller, Shipment.partner ...)
into a LEFT OUTER JOIN. That raised:

    NotSupportedError: FOR UPDATE cannot be applied to the nullable side of an outer join

`lock_rows()` locks only the main table's rows (`FOR UPDATE OF <table>`), so joined tables are read
but never locked. MySQL 8 and PostgreSQL both support this; on a backend that does not, it falls back
to a plain `select_for_update()`.
"""
from django.db import connections, router


def lock_rows(queryset):
    """Return `queryset` locked FOR UPDATE on its own table only. Call it inside `transaction.atomic()`."""
    connection = connections[router.db_for_write(queryset.model)]
    if connection.features.has_select_for_update_of:
        return queryset.select_for_update(of=("self",))
    return queryset.select_for_update()
