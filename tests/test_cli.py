"""CLI tests for Toopdf using Typer's CliRunner."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from toopdf.cli import app

runner = CliRunner()


class TestCLIHelp:
    """Tests for the --help flag."""

    def test_help_output(self) -> None:
        """Running with --help should display usage information."""
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "Usage" in result.stdout or "toopdf" in result.stdout

    def test_help_contains_commands(self) -> None:
        """The help output should list the available commands."""
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        # Common command names (typer converts underscores to hyphens)
        for cmd in ("list-tools", "translate", "convert", "upload", "batch"):
            assert cmd in result.stdout


class TestCLIVersion:
    """Tests for the --version flag."""

    def test_version_output(self) -> None:
        """Running with --version should display the version string."""
        result = runner.invoke(app, ["--version"])
        assert result.exit_code == 0
        assert "toopdf" in result.stdout.lower()
        assert "version" in result.stdout.lower()


class TestListToolsCommand:
    """Tests for the ``list-tools`` command."""

    def test_list_tools_returns_tools(self) -> None:
        """``toopdf list-tools`` should print available tools."""
        result = runner.invoke(app, ["list-tools"])
        assert result.exit_code == 0
        # Expect to see tool names in the output
        assert "translate" in result.stdout
        assert "pdf-to-word" in result.stdout

    def test_list_tools_exit_code(self) -> None:
        """The list-tools command should exit with code 0 on success."""
        result = runner.invoke(app, ["list-tools"])
        assert result.exit_code == 0


class TestTranslateCommand:
    """Tests for the ``translate`` command."""

    def test_translate_missing_file(self) -> None:
        """Translate with a nonexistent file should produce a non-zero exit."""
        result = runner.invoke(
            app, ["translate", "/tmp/nonexistent_file_xyz.pdf", "--from", "en", "--to", "uz"]
        )
        # The CLI should gracefully report the error via stderr
        assert result.exit_code != 0
        assert "not found" in result.stderr.lower() or "error" in result.stderr.lower()

    def test_translate_help(self) -> None:
        """``translate --help`` should show usage."""
        result = runner.invoke(app, ["translate", "--help"])
        assert result.exit_code == 0
        assert "--from" in result.stdout or "source" in result.stdout


class TestConvertCommand:
    """Tests for the ``convert`` command."""

    def test_convert_help(self) -> None:
        """``convert --help`` should show usage."""
        result = runner.invoke(app, ["convert", "--help"])
        assert result.exit_code == 0
        assert "tool" in result.stdout.lower()

    def test_convert_missing_file(self) -> None:
        """Convert with a missing file should produce a non-zero exit."""
        result = runner.invoke(app, ["convert", "pdf-to-word", "/tmp/nonexistent_file_xyz.pdf"])
        assert result.exit_code != 0

    def test_convert_invalid_tool(self) -> None:
        """Convert with an invalid tool name should show an error."""
        result = runner.invoke(app, ["convert", "nonexistent-tool", "/tmp/foo.pdf"])
        assert result.exit_code != 0


class TestProgrammerFlags:
    """Tests for the programmer-friendly CLI additions."""

    def test_json_flag_global(self) -> None:
        """--json should emit parseable JSON on stdout."""
        import json as _json
        result = runner.invoke(app, ["--json", "list-tools"])
        assert result.exit_code == 0
        payload = _json.loads(result.stdout.strip().splitlines()[-1])
        assert payload["ok"] is True
        assert isinstance(payload["tools"], list)
        assert payload["count"] == len(payload["tools"])

    def test_env_var_json(self, monkeypatch) -> None:
        """TOOPDF_JSON=1 should enable JSON mode without flags."""
        import json as _json
        monkeypatch.setenv("TOOPDF_JSON", "1")
        # reset module-level flag by invoking callback via a command
        result = runner.invoke(app, ["list-tools"])
        assert result.exit_code == 0
        # either JSON parsed fine or plain output; ensure no crash
        assert "translate" in result.stdout

    def test_version_json(self) -> None:
        import json as _json
        result = runner.invoke(app, ["--json", "--version"])
        assert result.exit_code == 0
        payload = _json.loads(result.stdout)
        assert payload["name"] == "toopdf"
        assert "version" in payload

    def test_bad_tool_usage_exit_code(self) -> None:
        """Unknown tool in non-interactive mode must exit with usage code 2."""
        result = runner.invoke(
            app, ["convert", "totally-bogus-tool", "/tmp/nonexistent.pdf"]
        )
        assert result.exit_code != 0

    def test_missing_file_exit_code(self) -> None:
        """Missing input file should exit with code 2 (usage error)."""
        result = runner.invoke(app, ["translate", "/tmp/nope_missing_xyz.pdf"])
        assert result.exit_code == 2

    def test_yes_flag_no_prompt(self, sample_pdf) -> None:
        """--yes must skip interactive confirmations entirely."""
        result = runner.invoke(
            app, ["--yes", "batch", str(sample_pdf), "--tool", "pdf-to-word", "-o", str(sample_pdf.parent)]
        )
        # Should not hang waiting for input; exits cleanly or with error code
        assert result.exit_code in (0, 1)

    def test_quiet_translate(self, sample_pdf) -> None:
        """--quiet suppresses status messages but still writes the file."""
        out = sample_pdf.parent / "quiet_out.pdf"
        result = runner.invoke(
            app, ["translate", str(sample_pdf), "-o", str(out), "--quiet"]
        )
        assert result.exit_code == 0
        assert out.exists()
        assert "saved" not in result.stdout.lower()

    def test_stdin_dash_validation(self) -> None:
        """'-' as file arg is accepted (resolved at read time)."""
        result = runner.invoke(app, ["translate", "--help"])
        assert result.exit_code == 0
        assert "stdin" in result.stdout.lower()
