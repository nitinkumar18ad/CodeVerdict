"""Owner policies, signed deliveries and commit-bound review approvals."""

from alembic import op

revision = "0004"
down_revision = "0003"

DDL = [
    """CREATE TABLE web_rules (
    owner BIGINT PRIMARY KEY REFERENCES users(github_id), rules TEXT NOT NULL)""",
    """CREATE TABLE webhook_receipts (
    delivery TEXT PRIMARY KEY, payload_hash TEXT UNIQUE NOT NULL)""",
    """CREATE TABLE web_pulls (
    repo TEXT NOT NULL REFERENCES web_repos(id) ON DELETE CASCADE,
    number INTEGER NOT NULL, sha TEXT NOT NULL, installation BIGINT NOT NULL,
    active INTEGER NOT NULL, stamp TEXT NOT NULL, approval TEXT, expires BIGINT,
    PRIMARY KEY(repo,number))""",
    """CREATE TABLE posted_reviews (fingerprint TEXT PRIMARY KEY)""",
]


def upgrade():
    for statement in DDL:
        op.execute(statement)


def downgrade():
    for table in ("posted_reviews", "web_pulls", "webhook_receipts", "web_rules"):
        op.drop_table(table)
