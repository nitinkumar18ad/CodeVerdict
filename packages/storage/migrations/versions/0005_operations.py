"""Keep admission history independent of reports and monitor the public worker."""

from alembic import op

revision = "0005"
down_revision = "0004"

DDL = [
    """CREATE TABLE web_usage (
        owner BIGINT NOT NULL, action TEXT NOT NULL, created BIGINT NOT NULL
    )""",
    "CREATE INDEX usage_owner ON web_usage(owner,action,created)",
    "CREATE INDEX usage_window ON web_usage(action,created)",
    """CREATE TABLE web_workers (
        name TEXT PRIMARY KEY, seen BIGINT NOT NULL, scanner_ok INTEGER NOT NULL
    )""",
]


def upgrade():
    for statement in DDL:
        op.execute(statement)
    op.execute("""INSERT INTO web_usage(owner,action,created)
        SELECT owner,'review',created FROM web_runs
        WHERE created > (EXTRACT(EPOCH FROM now()) - 3600) * 1000000000""")


def downgrade():
    op.drop_table("web_workers")
    op.drop_table("web_usage")
