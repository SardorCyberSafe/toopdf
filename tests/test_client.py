"""Unit tests for the Toopdf client.

Tests cover the async ``ToopdfClient`` (validation helpers, error behaviour,
path-traversal guards) and the sync ``Toopdf`` wrapper the CLI depends on.

Uses the automatic ``_patch_async_client`` fixture from conftest.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from toopdf.client import (
    ConvertResult,
    FileTooLargeError,
    PathTraversalError,
    Toopdf,
    ToopdfClient,
    UploadResult,
    ValidationError,
    _MAX_FILE_SIZE_BYTES,
    _raise_if_traversal,
    _validate_lang,
    _validate_tool,
)


# ===========================================================================
# Sync-wrapper tests
# ===========================================================================


class TestListTools:
    """Tests for ``Toopdf.list_tools()`` (sync wrapper)."""

    def test_lists_expected_tools(self, sample_pdf: Path) -> None:
        with Toopdf(api_key="test") as api:
            tools = api.list_tools()
        assert len(tools) >= 3
        names = [t.name for t in tools]
        assert "pdf-to-word" in names
        assert "translate" in names
        assert "compress" in names

    def test_returns_tool_info_objects(self, sample_pdf: Path) -> None:
        with Toopdf(api_key="test") as api:
            tools = api.list_tools()
        for tool in tools:
            assert hasattr(tool, "name")
            assert tool.name


class TestUploadSync:
    """Tests for ``Toopdf.upload()`` (sync wrapper)."""

    def test_upload_success(self, sample_pdf: Path) -> None:
        with Toopdf(api_key="test") as api:
            result = api.upload(sample_pdf)
        assert isinstance(result, UploadResult)
        assert result.file_id == "file_mock_001"


class TestTranslateSync:
    """Tests for ``Toopdf.translate()`` (sync wrapper)."""

    def test_translate_flow(self, sample_pdf: Path) -> None:
        with Toopdf(api_key="test") as api:
            result = api.translate(sample_pdf, from_lang="en", to_lang="uz")
        assert isinstance(result, Path)
        assert result.exists()
        content = result.read_bytes()
        assert b"%PDF-1.4" in content

    def test_translate_with_output_name(self, sample_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "my_translated.pdf"
        with Toopdf(api_key="test") as api:
            result = api.translate(sample_pdf, from_lang="en", to_lang="uz", output_name=str(out))
        assert result == out
        assert out.exists()


class TestConvertSync:
    """Tests for ``Toopdf.convert()`` (sync wrapper)."""

    def test_convert_flow(self, sample_pdf: Path) -> None:
        with Toopdf(api_key="test") as api:
            result = api.convert("pdf-to-word", sample_pdf)
        assert isinstance(result, ConvertResult)
        assert result.download_url is not None
        assert result.status == "ok"

    def test_convert_invalid_tool(self, sample_pdf: Path) -> None:
        with Toopdf(api_key="test") as api:
            with pytest.raises(ValidationError):
                api.convert("nonexistent-tool", sample_pdf)


# ===========================================================================
# Unit tests (standalone helpers, no client needed)
# ===========================================================================


class TestValidationFunctions:
    """Tests for the standalone validation helpers."""

    def test_validate_lang_accepts_valid(self) -> None:
        assert _validate_lang("en") == "en"
        assert _validate_lang("uz") == "uz"
        assert _validate_lang("fr") == "fr"

    def test_validate_lang_rejects_invalid(self) -> None:
        with pytest.raises(ValidationError, match="Invalid language code"):
            _validate_lang("")
        with pytest.raises(ValidationError, match="Invalid language code"):
            _validate_lang("eng")
        with pytest.raises(ValidationError, match="Invalid language code"):
            _validate_lang("123")
        with pytest.raises(ValidationError, match="Invalid language code"):
            _validate_lang("FR")  # regex is case-sensitive, only lowercase

    def test_validate_tool_accepts_known(self) -> None:
        assert _validate_tool("translate") == "translate"
        assert _validate_tool("pdf-to-word") == "pdf-to-word"

    def test_validate_tool_rejects_unknown(self) -> None:
        with pytest.raises(ValidationError, match="Unknown tool"):
            _validate_tool("")
        with pytest.raises(ValidationError, match="Unknown tool"):
            _validate_tool("nonexistent-tool")


class TestPathTraversal:
    """Tests for the ``_raise_if_traversal`` guard."""

    def test_absolute_path_allowed(self, tmp_path: Path) -> None:
        """Absolute paths should be accepted (they point to real files)."""
        f = tmp_path / "real.pdf"
        f.write_bytes(b"dummy")
        result = _raise_if_traversal(str(f))
        assert result == f

    def test_parent_reference_rejected(self) -> None:
        with pytest.raises(PathTraversalError, match="parent-directory"):
            _raise_if_traversal("uploads/../../etc/passwd")

    def test_legitimate_relative_path_ok(self, tmp_path: Path) -> None:
        import os
        old = Path.cwd()
        os.chdir(tmp_path)
        try:
            legit = Path("my.pdf")
            legit.write_bytes(b"dummy")
            result = _raise_if_traversal("my.pdf")
            assert result == Path("my.pdf")
        finally:
            os.chdir(old)


class TestFileTooLarge:
    """Tests for file-size enforcement in ``ToopdfClient.upload()``."""

    async def test_upload_rejects_oversized(self, tmp_path: Path) -> None:
        import os
        old = Path.cwd()
        os.chdir(tmp_path)
        try:
            large = Path("oversized.pdf")
            size = _MAX_FILE_SIZE_BYTES + 1
            large.write_bytes(b"\x00" * size)
            client = ToopdfClient(api_key="test-key")
            with pytest.raises(FileTooLargeError, match="exceeds the maximum"):
                await client.upload(large)
        finally:
            os.chdir(old)
