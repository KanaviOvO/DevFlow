from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest

from app.services.github.actions import ActionsPayloadError, decode_workflow_logs, get_workflow_run_logs, list_workflow_run_jobs


def zip_fixture(content="hello from CI"):
    buf = BytesIO()
    with ZipFile(buf, "w") as out:
        out.writestr("job.txt", content)
    return buf.getvalue()


@pytest.mark.parametrize("content_type", ["application/zip", "application/octet-stream", ""])
def test_zip_magic_accepts_object_storage_payload(content_type):
    assert "hello from CI" in decode_workflow_logs(zip_fixture(), content_type)


@pytest.mark.parametrize("payload,content_type", [
    (b"PK\x03\x04broken", "text/plain"),
    (b"not a zip", "application/zip"),
    (b"<html>sign in</html>", "text/html"),
    (b"\xef\xbb\xbf  <!DOCTYPE html><body>proxy error</body>", "text/plain; charset=utf-8"),
    (b"\x00invalid", "text/plain"),
])
def test_malformed_or_html_never_becomes_log(payload, content_type):
    with pytest.raises(ActionsPayloadError):
        decode_workflow_logs(payload, content_type)


def test_explicit_utf8_text_only():
    assert decode_workflow_logs("测试 passed".encode(), "Text/Plain; charset=utf-8") == "测试 passed"
    assert decode_workflow_logs(b"", "text/plain") == ""
    with pytest.raises(ActionsPayloadError):
        decode_workflow_logs(b"looks like text", "application/octet-stream")


@pytest.mark.asyncio
async def test_logs_use_final_response_after_redirect(monkeypatch):
    requests = []
    blob = zip_fixture()

    def reply(request):
        requests.append(request)
        if request.url.host == "api.github.com":
            return httpx.Response(302, headers={"Location": "https://storage.invalid/logs"})
        return httpx.Response(200, content=blob, headers={"Content-Type": "application/octet-stream"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(reply), **kw))
    log = await get_workflow_run_logs("fixture", "orders", 901, token="fixture", attempt=2)
    assert "hello from CI" in log
    assert requests[0].url.path.endswith("/901/attempts/2/logs")
    assert requests[1].url.host == "storage.invalid"
    assert "Authorization" not in requests[1].headers


@pytest.mark.asyncio
async def test_missing_jobs_field_is_not_successful_empty(monkeypatch):
    from app.services.github.client import GitHubClient
    payload = {}
    async def call(*args, **kwargs):
        return payload
    monkeypatch.setattr(GitHubClient, "get", call)
    with pytest.raises(ActionsPayloadError):
        await list_workflow_run_jobs("fixture", "orders", 901)
    payload["jobs"] = []
    assert await list_workflow_run_jobs("fixture", "orders", 901) == []
