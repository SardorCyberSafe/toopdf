"""Unit tests for the Toopdf client."""

from __future__ import annotations

from pathlib import Path

import pytest

from toopdf.client import Toopdf, UploadResult, VALID_TOOLS
from toopdf.exceptions import FileTooLargeError, InvalidLanguageError, InvalidToolError


class TestListTools:
    """Tests for list_tools()."""

    def test_returns_list_of_strings(self) -> None:
        with Toopdf() as api:
            tools = api.list_tools()
        assert isinstance(tools, list)
        assert len(tools) >= 30
        assert all(isinstance(t, str) for t in tools)
        assert "translate" in tools
        assert "pdf-to-word" in tools


class TestUpload:
    """Tests for upload()."""

    def test_upload_success(self, sample_pdf: Path) -> None:
        with Toopdf() as api:
            result = api.upload(sample_pdf)
        assert isinstance(result, UploadResult)
        assert result.document_id == 42

    def test_upload_missing_file(self) -> None:
        with Toopdf() as api:
            with pytest.raises(FileNotFoundError):
                api.upload("/nonexistent/file.pdf")

    def test_upload_file_too_large(self, tmp_path: Path) -> None:
        large = tmp_path / "large.pdf"
        size = 51 * 1024 * 1024
        large.write_bytes(b"\x00" * size)
        with Toopdf() as api:
            with pytest.raises(FileTooLargeError):
                api.upload(large)


class TestTranslate:
    """Tests for translate()."""

    def test_translate_flow(self, sample_pdf: Path) -> None:
        with Toopdf() as api:
            result = api.translate(sample_pdf, from_lang="en", to_lang="uz")
        assert isinstance(result, Path)
        assert result.exists()
        content = result.read_bytes()
        assert b"%PDF-1.4" in content
        result.unlink(missing_ok=True)

    def test_translate_invalid_language(self, sample_pdf: Path) -> None:
        with Toopdf() as api:
            with pytest.raises(InvalidLanguageError):
                api.translate(sample_pdf, from_lang="en", to_lang="invalid")


class TestConvert:
    """Tests for convert()."""

    def test_convert_flow(self, sample_pdf: Path) -> None:
        with Toopdf() as api:
            result = api.convert("pdf-to-word", sample_pdf)
        assert isinstance(result, dict)
        assert "status" in result

    def test_convert_invalid_tool(self, sample_pdf: Path) -> None:
        with Toopdf() as api:
            with pytest.raises(InvalidToolError):
                api.convert("nonexistent-tool", sample_pdf)


class TestCSRF:
    """Tests for CSRF token fetching."""

    def test_csrf_fetched_directly(self) -> None:
        """Test that csrf_from extracts the token correctly."""
        from toopdf.client import ToopdfClient
        import asyncio
        
        async def _test():
            client = ToopdfClient(base_url="https://deftpdf.com")
            # Don't call _get_client, just use the client directly
            token = await client.csrf_from("/translate")
            return token, client._csrf
        
        token, csrf = asyncio.run(_test())
        assert token == "fake-csrf-abc"
        assert csrf == "fake-csrf-abc"


class TestValidation:
    """Tests for input validation."""

    def test_tool_validation(self) -> None:
        with Toopdf() as api:
            with pytest.raises(InvalidToolError):
                api._client._validate_tool("not-a-tool")
