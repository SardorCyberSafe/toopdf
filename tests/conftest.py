"""Pytest fixtures for Toopdf tests."""

from __future__ import annotations

import tempfile
from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pytest_mock import MockerFixture


@pytest.fixture(autouse=True)
def _patch_async_client(mocker: MockerFixture) -> None:
    """Auto-use: patch httpx.AsyncClient for every test."""

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def request(self, method, url, **kwargs):
            from httpx import Request, Response

            req = Request(method, url)

            # CSRF page
            if "csrf" in url.lower() or url.endswith("/translate"):
                return Response(200, request=req, text='<html><head><meta name="csrf-token" content="fake-csrf-abc" /></head></html>')

            # Upload
            if url.endswith("/tool/upload"):
                return Response(200, request=req, json={
                    "status": "success",
                    "document_id": 42,
                    "files": [1],
                    "upload_id": "up_98765",
                    "document_uuid": "doc-uuid-abc",
                    "document_operation_id": "op-def123",
                    "result_upload_token": "tok_xyz",
                })

            # Translate page
            if "create_translate_page" in url:
                return Response(200, request=req, json={"token": "translate-page-token"})

            # Translate PDF
            if url.endswith("/create_translate_pdf"):
                return Response(200, request=req, json={"url": "https://deftpdf.com/download/result.pdf"})

            # Download
            if url.endswith("/download/result.pdf"):
                return Response(200, request=req, content=b"%PDF-1.4 fake translated content\n")

            # Convert
            if "process_" in url:
                return Response(200, request=req, json={
                    "download_url": "https://deftpdf.com/dl/abc",
                    "status": "completed",
                })

            return Response(404, request=req, json={"error": f"not found: {url}"})

        async def aclose(self):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        @property
        def is_closed(self):
            return False

        @property
        def headers(self) -> dict:
            return {}

        @headers.setter
        def headers(self, val):
            pass

        @property
        def cookies(self):
            class _FakeCookies:
                def items(self):
                    return []
            return _FakeCookies()

    mocker.patch("httpx.AsyncClient", return_value=_FakeAsyncClient())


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
