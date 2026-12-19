"""Public GitHub reads with bounded retries and credential-free archive downloads."""

import gzip
import io
import os
import tarfile
import time
import zlib
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

MAX_DOWNLOAD = 32 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024


class ImportFailure(ValueError):
    """Messages must never contain credentials, HTTP bodies or untrusted paths."""

    status = 422


class DownloadLimit(ImportFailure):
    """An archive that exceeds these bounds may be retried as selected files."""


class QuotaExceeded(ImportFailure):
    status = 429


class Unavailable(ImportFailure):
    status = 503


def public_auth():
    client_id = os.getenv("GITHUB_CLIENT_ID")
    secret = os.getenv("GITHUB_CLIENT_SECRET")
    if client_id and secret:
        return httpx.BasicAuth(client_id, secret)
    return None


def delay(headers):
    value = headers.get("retry-after")
    now = time.time()
    seconds = None
    if value:
        try:
            seconds = (
                int(value) if value.isdecimal() else parsedate_to_datetime(value).timestamp() - now
            )
        except (ValueError, TypeError, OverflowError, OSError):
            seconds = 60
    if headers.get("x-ratelimit-remaining") == "0":
        try:
            seconds = max(seconds or 0, int(headers["x-ratelimit-reset"]) - now)
        except (ValueError, KeyError, OverflowError):
            seconds = max(seconds or 0, 60)
    return max(1, seconds) if seconds is not None else None


def download(client, url, limit, *, accept="application/json"):
    headers = {"Accept": accept, "Accept-Encoding": "identity"}
    auth = public_auth() if url.startswith("https://api.github.com/") else None
    deadline = time.monotonic() + 45
    for attempt in range(3):
        pause = 2**attempt
        try:
            with client.stream(
                "GET", url, headers=headers, auth=auth, follow_redirects=False
            ) as response:
                code = response.status_code
                if code == 200:
                    data = bytearray()
                    for chunk in response.iter_bytes(65536):
                        if time.monotonic() > deadline:
                            raise Unavailable("GitHub download timed out. Retry the review.")
                        if len(data) + len(chunk) > limit:
                            raise DownloadLimit(f"GitHub response exceeds {limit // 1024} KiB.")
                        data.extend(chunk)
                    return bytes(data)
                wait = delay(response.headers)
                if code == 429 or (code == 403 and wait is not None):
                    # Never retry a secondary limit immediately, or tie up a worker for an hour.
                    wait = wait or 60
                    if wait > 3 or attempt == 2:
                        if wait > 86400:
                            raise QuotaExceeded("GitHub rate limit reached. Retry later.")
                        reset = datetime.fromtimestamp(time.time() + wait + 1, UTC)
                        raise QuotaExceeded(
                            f"GitHub rate limit reached. Retry after {reset:%Y-%m-%d %H:%M:%S} UTC."
                        )
                    pause = max(wait, pause)
                elif code == 401:
                    raise ImportFailure("GitHub rejected the OAuth app credentials. Check .env.")
                elif code == 403:
                    raise ImportFailure("GitHub denied access. Check public access or retry later.")
                elif code == 404:
                    raise ImportFailure("GitHub could not find this public repository or revision.")
                elif code not in {408, 500, 502, 503, 504}:
                    raise ImportFailure(f"GitHub returned HTTP {code}. Check the URL and revision.")
                elif wait and wait > 3:
                    raise Unavailable("GitHub is busy. Retry later.")
                else:
                    pause = max(wait or 0, pause)
        except httpx.TransportError:
            pass
        if attempt == 2 or time.monotonic() + pause >= deadline:
            break
        time.sleep(pause)
    raise Unavailable("GitHub unavailable after retries. Check network access and retry.")


def archive_blobs(client, repo, sha, eligible):
    """Read only tracked regular files. Never extract, follow links or execute repository code."""
    raw = download(
        client,
        f"https://codeload.github.com/{repo}/tar.gz/{sha}",
        MAX_DOWNLOAD,
        accept="application/octet-stream",
    )
    wanted = {entry["path"]: entry for entry in eligible}
    blobs = {}
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            expanded = stream.read(MAX_EXPANDED + 1)
        if len(expanded) > MAX_EXPANDED:
            raise DownloadLimit("GitHub archive exceeds the expanded size limit.")
        root = repo.split("/")[1] + "-" + sha
        with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as archive:
            for number, member in enumerate(archive):
                if number >= 50000:
                    raise DownloadLimit("Too many GitHub archive entries.")
                prefix, _, path = member.name.partition("/")
                if prefix.casefold() != root.casefold() or ".." in path.split("/"):
                    raise ImportFailure("GitHub archive does not match the pinned commit.")
                if path not in wanted:
                    continue
                entry = wanted.pop(path)
                if not member.isfile() or member.issparse() or member.size != entry["size"]:
                    raise ImportFailure("GitHub archive entry does not match the Git tree.")
                with archive.extractfile(member) as source:
                    blobs[entry["sha"]] = source.read()
    except (OSError, EOFError, tarfile.TarError, zlib.error, OverflowError) as exc:
        raise ImportFailure("Invalid or incomplete GitHub archive. Retry the review.") from exc
    if wanted:
        raise ImportFailure("Archive missing tracked files. Check .gitattributes export-ignore.")
    return blobs
