from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile
from zlib import error as ZipDecompressionError

from app.services.github.client import GitHubClient


class ActionsPayloadError(ValueError):
    """A successful HTTP response did not contain the expected Actions data."""


def _list_field(payload, key: str) -> list[dict]:
    if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
        raise ActionsPayloadError(f"Invalid GitHub Actions {key} payload")
    rows = payload[key]
    if any(not isinstance(row, dict) for row in rows):
        raise ActionsPayloadError(f"Invalid GitHub Actions {key} row")
    return rows


async def list_workflow_runs(owner: str, repo: str, token: str | None = None, limit: int = 30, base_url: str | None = None) -> list[dict]:
    client = GitHubClient(token, base_url)
    return _list_field(await client.get(f"/repos/{owner}/{repo}/actions/runs", {"per_page": limit}), "workflow_runs")


def _run_path(owner: str, repo: str, run_id: int, attempt: int | None) -> str:
    path = f"/repos/{owner}/{repo}/actions/runs/{run_id}"
    return f"{path}/attempts/{attempt}" if attempt is not None else path


async def list_workflow_run_jobs(owner: str, repo: str, run_id: int, token: str | None = None, base_url: str | None = None, *, attempt: int | None = None) -> list[dict]:
    client = GitHubClient(token, base_url)
    path = _run_path(owner, repo, run_id, attempt)
    return _list_field(await client.get(f"{path}/jobs", {"per_page": 100}), "jobs")


_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_HTML = re.compile(r"<!doctype\s+html\b|<\s*/?\s*(?:html|head|body|title|form|script)(?:\s|>|/)", re.I)


def decode_workflow_logs(payload: bytes, content_type: str, max_chars: int = 80000) -> str:
    if payload.startswith(_ZIP_MAGIC):
        try:
            with ZipFile(BytesIO(payload)) as archive:
                parts: list[str] = []
                remaining = max(0, max_chars)
                for item in sorted(archive.infolist(), key=lambda entry: entry.filename):
                    if not remaining:
                        break
                    if item.is_dir():
                        continue
                    with archive.open(item) as log:
                        text = log.read(remaining * 4).decode("utf-8", errors="replace")
                    if _HTML.search(text.lstrip("\ufeff")[:2048]) or item.filename.lower().endswith((".html", ".htm")):
                        raise ActionsPayloadError("HTML is not GitHub Actions log evidence")
                    part = f"### {item.filename}\n{text}"[:remaining]
                    parts.append(part)
                    remaining = max(0, remaining - len(part) - 2)
                return "\n\n".join(parts)[:max_chars]
        except (BadZipFile, EOFError, RuntimeError, NotImplementedError, ZipDecompressionError) as exc:
            raise ActionsPayloadError("Invalid or unreadable GitHub Actions ZIP log archive") from exc

    if content_type.split(";", 1)[0].strip().lower() != "text/plain":
        raise ActionsPayloadError("Expected a GitHub Actions ZIP archive or explicit text/plain")
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ActionsPayloadError("Invalid UTF-8 plain-text log") from exc
    if "\x00" in text or _HTML.search(text):
        raise ActionsPayloadError("HTML or binary content is not GitHub Actions log evidence")
    return text[:max_chars]


async def get_workflow_run_logs(owner: str, repo: str, run_id: int, token: str | None = None, base_url: str | None = None, max_chars: int = 80000, *, attempt: int | None = None) -> str:
    client = GitHubClient(token, base_url)
    response = await client.get_bytes_response(f"{_run_path(owner, repo, run_id, attempt)}/logs")
    return decode_workflow_logs(response.content, response.headers.get("content-type", ""), max_chars)
