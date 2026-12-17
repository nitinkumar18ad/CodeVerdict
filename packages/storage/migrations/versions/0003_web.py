"""Persist web sessions, immutable snapshot references and leased analysis jobs."""

from alembic import op

revision = "0003"
down_revision = "0002"

DDL = [
    """CREATE TABLE web_sessions (
 digest TEXT PRIMARY KEY, owner BIGINT NOT NULL REFERENCES users(github_id),
 login TEXT NOT NULL, expires BIGINT NOT NULL
)""",
    """CREATE TABLE web_preferences (
 owner BIGINT PRIMARY KEY REFERENCES users(github_id), weights TEXT NOT NULL
)""",
    """CREATE TABLE web_repos (
 id TEXT PRIMARY KEY, owner BIGINT NOT NULL REFERENCES users(github_id),
 github_id BIGINT NOT NULL, name TEXT NOT NULL, updated BIGINT NOT NULL,
 UNIQUE(owner,github_id)
)""",
    """CREATE TABLE web_snapshots (
 id TEXT PRIMARY KEY, repo TEXT NOT NULL REFERENCES web_repos(id) ON DELETE CASCADE,
 sha TEXT NOT NULL, ref TEXT NOT NULL, created BIGINT NOT NULL, UNIQUE(repo,sha)
)""",
    """CREATE TABLE web_runs (
 id TEXT PRIMARY KEY, snapshot TEXT NOT NULL REFERENCES web_snapshots(id) ON DELETE CASCADE,
 owner BIGINT NOT NULL REFERENCES users(github_id), request_key TEXT NOT NULL,
 state TEXT NOT NULL, stage TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0,
 total INTEGER NOT NULL DEFAULT 0, created BIGINT NOT NULL, lease BIGINT,
 generation INTEGER NOT NULL DEFAULT 0, weights TEXT NOT NULL, error TEXT, report TEXT,
 UNIQUE(owner,request_key)
)""",
    "CREATE INDEX web_queue ON web_runs(state,lease,created)",
    "CREATE INDEX web_history ON web_runs(owner,created)",
    "CREATE INDEX web_snapshot_lookup ON web_runs(snapshot)",
]


def upgrade():
    for statement in DDL:
        op.execute(statement)


def downgrade():
    for name in ("web_runs", "web_snapshots", "web_repos", "web_preferences", "web_sessions"):
        op.drop_table(name)
