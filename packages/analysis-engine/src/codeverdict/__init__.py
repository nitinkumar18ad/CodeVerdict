"""Shared repository contracts for the API and future MCP client."""

from pathlib import PurePosixPath

LANGUAGES = {".py": "python", ".js": "javascript", ".jsx": "javascript",
             ".ts": "typescript", ".tsx": "typescript", ".mjs": "javascript",
             ".cjs": "javascript", ".mts": "typescript", ".cts": "typescript"}


def source_language(path: str) -> str | None:
    """Classify by suffix only. This does not authorize filesystem access."""
    return LANGUAGES.get(PurePosixPath(path).suffix.lower())
