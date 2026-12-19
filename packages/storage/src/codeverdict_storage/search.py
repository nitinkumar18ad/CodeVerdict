"""PostgreSQL holds authoritative access boundaries and text. Qdrant stores vectors only."""

import hashlib
import json
import os
import uuid
from itertools import batched

import httpx
from sqlalchemy import text

from codeverdict_storage import COLLECTION, engine


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def qdrant(action, body):
    port = int(os.getenv("QDRANT_PORT", "56333"))
    base = f"http://{os.getenv('QDRANT_HOST', '127.0.0.1')}:{port}/collections/{COLLECTION}/points"
    method = "PUT" if action.partition("?")[0] == "" else "POST"
    response = httpx.request(method, base + action, json=body, timeout=20, trust_env=False)
    response.raise_for_status()
    return response.json()["result"]


class Index:
    def __init__(self, owner: str, repository: str, sha: str, version: str):
        if not owner.strip() or not repository or not sha or not version:
            raise ValueError("Missing scope")
        self.owner = fingerprint(owner)
        self.version = version
        self.scope = fingerprint(owner, repository.lower(), sha, version)
        self.match = {"must": [{"key": "scope", "match": {"value": self.scope}}]}

    def _lock(self, conn):
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"),
                     {"s": self.scope})

    def purge(self):
        # SQL deletion revokes access even when a subsequent vector delete needs retrying.
        with engine.begin() as conn:
            self._lock(conn)
            conn.execute(text("DELETE FROM search_chunks WHERE scope=:s"), {"s": self.scope})
        with engine.begin() as conn:
            self._lock(conn)
            if not conn.scalar(text("SELECT 1 FROM search_chunks WHERE scope=:s LIMIT 1"),
                               {"s": self.scope}):
                qdrant("/delete?wait=true", {"filter": self.match})

    def replace(self, chunks, encoder):
        if not chunks or self.version != encoder.version:
            raise ValueError("Empty index or incompatible model")
        rows, texts = [], {}
        for part in chunks:
            meta = part.copy()
            value = meta.pop("representation")
            key = fingerprint(self.version, value)
            texts[key] = value
            rows.append(dict(id=str(uuid.uuid4()), owner=self.owner, scope=self.scope,
                             key=key, path=meta["path"], first=meta["start_line"],
                             meta=json.dumps(meta), content=value))
        with engine.connect() as conn:
            cache = dict(conn.execute(text("""
                SELECT DISTINCT ON (cache_key) cache_key, embedding FROM search_chunks
                WHERE owner_key=:owner AND cache_key = ANY(:keys)
            """), {"owner": self.owner, "keys": list(texts)}).all())
        missing = sorted(texts.keys() - cache.keys())
        for group in batched(missing, 16, strict=False):
            values = encoder.encode([texts[key] for key in group])
            cache.update(zip(group, values, strict=True))
        with engine.begin() as conn:
            self._lock(conn)
            old = conn.scalars(text("DELETE FROM search_chunks WHERE scope=:s RETURNING id"),
                               {"s": self.scope}).all()
            for batch in batched(rows, 64, strict=False):
                points = []
                for row in batch:
                    row["vector"] = cache[row["key"]]
                    points.append({"id": row["id"], "vector": row["vector"],
                                   "payload": {"scope": self.scope, "path": row["path"],
                                               "line": row["first"]}})
                conn.execute(text("""
                    INSERT INTO search_chunks
                    (id,owner_key,scope,cache_key,path,first_line,metadata,terms,embedding)
                    VALUES (:id,:owner,:scope,:key,:path,:first,CAST(:meta AS jsonb),
                            to_tsvector('simple', :content),:vector)
                """), list(batch))
                qdrant("?wait=true", {"points": points})
        for batch in batched(old, 256, strict=False):
            qdrant("/delete?wait=true", {"points": [str(uid) for uid in batch]})
        return {"chunks": len(rows), "embedded": len(missing), "reused": len(rows) - len(missing)}

    def previous(self):
        with engine.connect() as conn:
            return conn.scalars(text("""
                SELECT metadata FROM search_chunks WHERE scope=:s ORDER BY path, first_line
            """), {"s": self.scope}).all()

    def candidates(self, query, vector):
        lexical, dense = [], []
        params = {"s": self.scope, "q": query}
        with engine.connect() as conn:
            if query:
                lexical = conn.scalars(text("""
                    SELECT id::text FROM search_chunks, plainto_tsquery('simple', :q) q
                    WHERE scope=:s AND terms @@ q
                    ORDER BY ts_rank_cd(terms,q) DESC, path, first_line LIMIT 32
                """), params).all()
            if vector is not None:
                result = qdrant("/query", {"filter": self.match, "query": vector, "limit": 32})
                dense = [p["id"] for p in result["points"]]
        return lexical, dense

    def read(self, ids):
        if not ids:
            return {}
        with engine.connect() as conn:
            return dict(conn.execute(text("""
                SELECT id::text, metadata FROM search_chunks
                WHERE scope=:s AND id::text = ANY(:ids)
            """), {"s": self.scope, "ids": ids}).all())

    def location(self, path, line):
        """Return only an already screened chunk covering this static finding."""
        with engine.connect() as conn:
            return conn.scalar(text("""
                SELECT metadata FROM search_chunks
                WHERE scope=:s AND path=:p AND first_line<=:line
                  AND CAST(metadata->>'end_line' AS integer)>=:line
                ORDER BY first_line DESC LIMIT 1
            """), {"s": self.scope, "p": path, "line": line})

    def dependency(self, path):
        with engine.connect() as conn:
            return conn.execute(text("""
                SELECT id::text, metadata FROM search_chunks
                WHERE scope=:s AND path=:path
                ORDER BY (metadata->>'symbol' = ''), first_line LIMIT 1
            """), {"s": self.scope, "path": path}).first()
