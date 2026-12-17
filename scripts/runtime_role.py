"""Provision the runtime role using the local administrator connection."""

import os
import re

from psycopg import sql
from repolens_storage import engine


def provision():
    password = os.environ["APP_DB_PASSWORD"]
    if not re.fullmatch("[a-f0-9]{64}", password):
        raise ValueError("Use a generated APP_DB_PASSWORD")
    with engine.begin() as db:
        conn = db.connection.driver_connection
        role = conn.execute(
            "SELECT rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls "
            "FROM pg_roles WHERE rolname='repolens_app'"
        ).fetchone()
        if role is None:
            conn.execute("CREATE ROLE repolens_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
        elif any(role):
            raise RuntimeError("Refusing privileged runtime role")
        conn.execute(sql.SQL("ALTER ROLE repolens_app PASSWORD {}").format(sql.Literal(password)))
        conn.execute("GRANT USAGE ON SCHEMA public TO repolens_app")
        conn.execute("GRANT SELECT ON alembic_version TO repolens_app")
        conn.execute("""GRANT SELECT,INSERT,UPDATE,DELETE ON users,web_sessions,web_preferences,
            web_repos,web_snapshots,web_runs,web_rules,webhook_receipts,web_pulls,posted_reviews
            TO repolens_app""")


if __name__ == "__main__":
    provision()
