"""Pytest fixtures for Toopdf tests.

Patches httpx.AsyncClient globally so all client instances get mocked responses.
"""

from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator, Generator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pytest_mock import MockerFixture


@pytest.fixture(autouse=True)
def _patch_async_client(mocker: MockerFixture) -> None:
    """Auto-use: patch httpx.AsyncClient for every test so no real HTTP calls."""

    class _AsyncBytesIter:
        """Helper to provide an async iterator over bytes."""
        def __init__(self, data: bytes):
            self._data = data
            self._pos = 0

        def __aiter__(self):
            return self

        async def __anext__(self) -> bytes:
            chunk_size = 4096
            if self._pos >= len(self._data):
                raise StopAsyncIteration
            chunk = self._data[self._pos:self._pos + chunk_size]
            self._pos += chunk_size
            return chunk

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def get(self, url, **kwargs):
            return await self.request("GET", url, **kwargs)

        async def post(self, url, **kwargs):
            return await self.request("POST", url, **kwargs)

        async def put(self, url, **kwargs):
            return await self.request("PUT", url, **kwargs)

        async def request(self, method, url, **kwargs):
            req = httpx.Request(method, url)
            if url.endswith("/api/tools"):
                return httpx.Response(200, request=req, json={
                    "tools": [
                        {"name": "pdf-to-word", "label": "PDF to Word", "description": "Convert PDF to Word"},
                        {"name": "translate", "label": "Translate PDF", "description": "Translate PDF content"},
                        {"name": "compress", "label": "Compress PDF", "description": "Reduce PDF file size"},
                    ],
                    "count": 3,
                })
            if "/api/upload/start" in url:
                return httpx.Response(200, request=req, json={"upload_url": "/api/upload/test-123"})
            if "/api/upload/" in url and "start" not in url:
                return httpx.Response(200, request=req, json={
                    "file_id": "file_mock_001",
                    "filename": "test.pdf",
                    "size_bytes": 1024,
                })
            if "/api/convert" in url:
                return httpx.Response(200, request=req, json={
                    "download_url": "https://example.com/download/result.pdf",
                    "file_id": "file_result_1",
                    "status": "ok",
                })
            if "/api/translate" in url:
                return httpx.Response(200, request=req, json={
                    "download_url": "https://example.com/download/translated.pdf",
                    "file_id": "file_translated_1",
                    "status": "ok",
                })
            if "csrf" in url.lower():
                return httpx.Response(200, request=req, json={"token": "fake-csrf-token-abc123"})
            return httpx.Response(404, request=req, json={"error": f"not found: {url}"})

        def stream(self, method, url, **kwargs):
            """Return a mock streaming response for download URLs.

            NOTE: This is NOT async — httpx.AsyncClient.stream() returns an
            async context manager synchronously, not a coroutine.
            """
            content = b"%PDF-1.4 fake translated content\n"
            return _FakeStreamResponse(content)

        async def aclose(self):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        @property
        def is_closed(self):
            return False

        headers: dict = {}

    class _FakeStreamResponse:
        """Mimics an httpx streaming response for download()."""

        def __init__(self, content: bytes):
            self._content = content
            self.headers = {"Content-Length": str(len(content))}

        def raise_for_status(self):
            pass

        async def aiter_bytes(self):
            yield self._content

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    mocker.patch("httpx.AsyncClient", return_value=_FakeAsyncClient())


@pytest.fixture
def mock_client() -> Generator[Any, None, None]:
    """Return a sync ``Toopdf`` wrapper ready to use."""
    from toopdf.client import Toopdf

    with Toopdf(api_key="test-api-key") as client:
        yield client


@pytest.fixture
def sample_pdf() -> Generator[Path, None, None]:
    """Create a minimal temporary PDF file for testing."""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n")
        f.write(b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n")
        f.write(b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n")
        f.write(b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n")
        f.write(b"0000000058 00000 n \n0000000115 00000 n \n")
        f.write(b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n190\n%%EOF\n")
        pdf_path = Path(f.name)
    yield pdf_path
    pdf_path.unlink(missing_ok=True)
