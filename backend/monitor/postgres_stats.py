"""Read-only PostgreSQL statistics for the monitoring server's own database.

No agent, no privileges beyond the existing Django connection. On non-PostgreSQL
backends or query failures the module reports 'unavailable' instead of zero.
"""
import logging

from django.db import DatabaseError, connection

logger = logging.getLogger('monitor.postgres_stats')
MAX_TABLES = 10


def collect():
    if connection.vendor != 'postgresql':
        return {'status': 'unavailable', 'reason': 'not_postgresql', 'database': '', 'size_bytes': None, 'tables': []}
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database()')
            database = str(cursor.fetchone()[0])[:128]
            cursor.execute('SELECT pg_database_size(current_database())')
            size = int(cursor.fetchone()[0])
            cursor.execute(
                "SELECT n.nspname || '.' || c.relname, pg_total_relation_size(c.oid)"
                " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                " WHERE c.relkind IN ('r', 'm', 'p') AND n.nspname NOT LIKE 'pg\\_%%'"
                " AND n.nspname <> 'information_schema'"
                " ORDER BY 2 DESC LIMIT %s",
                [MAX_TABLES],
            )
            tables = [{'name': str(name)[:256], 'size_bytes': int(size)} for name, size in cursor.fetchall()]
        return {'status': 'ok', 'reason': '', 'database': database, 'size_bytes': size, 'tables': tables}
    except (DatabaseError, ValueError, TypeError) as exc:
        logger.warning('PostgreSQL statistics unavailable: %s', type(exc).__name__)
        return {'status': 'unavailable', 'reason': 'query_failed', 'database': '', 'size_bytes': None, 'tables': []}