from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE search_chunks (
            id uuid PRIMARY KEY,
            owner_key text NOT NULL,
            scope text NOT NULL,
            cache_key text NOT NULL,
            path text NOT NULL,
            first_line integer NOT NULL,
            metadata jsonb NOT NULL,
            terms tsvector NOT NULL,
            embedding real[] NOT NULL CHECK (cardinality(embedding) = 384)
        )
    """)
    op.execute("CREATE INDEX search_scope ON search_chunks(scope, path, first_line)")
    op.execute("CREATE INDEX search_cache ON search_chunks(owner_key, cache_key)")
    op.execute("CREATE INDEX search_terms ON search_chunks USING gin(terms)")


def downgrade() -> None:
    op.drop_table("search_chunks")
