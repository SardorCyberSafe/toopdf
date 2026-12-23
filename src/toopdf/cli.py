"""
CLI interface for Toopdf — PDF processing tool.

Designed with programmers in mind:

* Machine-readable output  → ``--json`` (global) or ``TOOPDF_JSON=1``
* Non-interactive / CI     → ``--yes`` (global), ``NO_COLOR``, non-TTY auto-detect
* Unix pipelines           → ``-`` reads from stdin, results printed to stdout
* Proper exit codes        → 0 ok, 1 error, 2 usage, 130 interrupted
* Quiet by default         → human decoration only on a TTY; logs go to stderr
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Iterator, List, Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.prompt import Confirm
from rich.table import Table

from toopdf.client import Toopdf, VALID_TOOLS

# ---------------------------------------------------------------------------
# Globals
# ---------------------------------------------------------------------------

app = typer.Typer(
    name="toopdf",
    help="PDF processing tool — translate, convert, and more.",
    add_completion=True,
    rich_markup_mode="rich",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
    pretty_exceptions_enable=False,
)

# force_terminal=False: when stdout is piped/redirected, Rich strips ANSI
# codes automatically — JSON and file lists stay machine-parseable.
console = Console(force_terminal=None if sys.stdout.isatty() else False)
err_console = Console(stderr=True, force_terminal=None if sys.stderr.isatty() else False)

# Global state (set by the main callback / environment)
verbose_mode: bool = False
json_mode: bool = False
assume_yes: bool = False


def _is_tty() -> bool:
    """True when stdout is an interactive terminal.

    Honour the NO_COLOR convention and TOOPDF_NO_TTY=1 (test/CI override).
    """
    if os.environ.get("TOOPDF_NO_TTY"):
        return False
    if "NO_COLOR" in os.environ:
        return False
    return sys.stdout.isatty()


def _decoration_enabled() -> bool:
    """Rich panels/spinners/tables only make sense on a TTY without --json."""
    return _is_tty() and not json_mode


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def _setup_logging(verbose: bool) -> None:
    """Configure the root logger (always to stderr so stdout stays clean)."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stderr,
    )


# ---------------------------------------------------------------------------
# Error handling / exit codes
# ---------------------------------------------------------------------------

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130


class CliError(Exception):
    """A recognised, user-facing error that should not produce a traceback."""

    def __init__(self, message: str, *, code: int = EXIT_ERROR) -> None:
        self.message = message
        self.code = code
        super().__init__(message)


def _emit_error(message: str) -> None:
    """Report an error on stderr (JSON payload when --json is active)."""
    if json_mode:
        err_console.print(json.dumps({"ok": False, "error": message}))
    else:
        err_console.print(f"[red]✗[/] {message}")


def _handle_error(func):
    """Decorator: catch exceptions and print user-friendly messages."""

    from functools import wraps

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except typer.Exit as e:
            raise typer.Exit(code=e.exit_code or EXIT_OK)
        except CliError as e:
            _emit_error(e.message)
            raise typer.Exit(code=e.code)
        except KeyboardInterrupt:
            _emit_error("Interrupted.")
            raise typer.Exit(code=EXIT_INTERRUPTED)
        except Exception as e:
            if verbose_mode:
                err_console.print_exception(show_locals=False)
            if json_mode:
                _emit_error(str(e))
            else:
                err_console.print(f"[red]✗[/] [bold]Error:[/] {escape(str(e))}")
            raise typer.Exit(code=EXIT_ERROR)

    return wrapper


# ---------------------------------------------------------------------------
# JSON output helper
# ---------------------------------------------------------------------------


def _print_json(payload: dict) -> None:
    payload = {"ok": payload.get("ok", True), **payload}
    # Plain print (no Rich highlighting/wrapping): guaranteed parseable JSON.
    console.print(json.dumps(payload, default=str), highlight=False, soft_wrap=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_path(path: str) -> Path:
    """Resolve *path* and validate it is an existing file. ``-`` means stdin."""
    if path == "-":
        return Path("-")
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise CliError(
            f"File not found: [bold]{escape(str(p))}[/]" if not json_mode
            else f"File not found: {p}",
            code=EXIT_USAGE,
        )
    if not p.is_file():
        raise CliError(
            f"Not a file: [bold]{escape(str(p))}[/]" if not json_mode
            else f"Not a file: {p}",
            code=EXIT_USAGE,
        )
    return p


@contextlib.contextmanager
def _materialize(src: Path) -> Iterator[Path]:
    """Yield a real filesystem path for *src*; pipe stdin into a temp file for '-'."""
    if str(src) != "-":
        yield src
        return
    fd, tmp_name = tempfile.mkstemp(prefix="toopdf-", suffix=".pdf")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            data = sys.stdin.buffer.read()
            if not data:
                raise CliError("No data received on stdin.", code=EXIT_USAGE)
            fh.write(data)
        yield tmp
    finally:
        tmp.unlink(missing_ok=True)


def _format_size(size_bytes: int) -> str:
    """Human-readable file size."""
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"


def _write_result(result: Any, target: Path) -> None:
    """Write the API result (bytes / dict / object with .content) to *target*."""
    if isinstance(result, bytes):
        target.write_bytes(result)
    elif isinstance(result, dict) and "content" in result:
        target.write_bytes(result["content"])
    elif hasattr(result, "content") and getattr(result, "content") is not None:
        content = result.content
        if isinstance(content, str):
            target.write_text(content)
        else:
            target.write_bytes(content)
    else:
        target.write_bytes(str(result).encode())


def _save_result(result: Any, out: Path) -> None:
    """Persist a command result (Path passthrough or raw payload) to *out*."""
    if isinstance(result, Path) and result.exists():
        if result != out:
            shutil.copy(result, out)
            result.unlink(missing_ok=True)
    else:
        _write_result(result, out)


def _result_bytes(result: Any) -> bytes:
    if isinstance(result, bytes):
        return result
    if isinstance(result, Path) and result.exists():
        return result.read_bytes()
    if isinstance(result, dict):
        c = result.get("content", b"")
        return c.encode() if isinstance(c, str) else c
    return str(result).encode()


def _emit_output(out: Path, label: str) -> None:
    """Report a saved file: plain path on stdout (pipe-friendly) or styled text."""
    if json_mode:
        _print_json({
            "output": str(out),
            "size": out.stat().st_size if out.exists() else 0,
        })
    elif not _is_tty():
        # Non-interactive: just the path, so `toopdf ... | xargs` works
        console.print(str(out))
    else:
        console.print(f"[bold green]✓[/] {label} saved to [bold]{escape(str(out))}[/]")


def _confirm(question: str, default: bool = True) -> bool:
    """Interactive confirmation; auto-yes in --yes / non-TTY / --json modes."""
    if assume_yes or json_mode or not _is_tty():
        return True
    return Confirm.ask(question, default=default)


def _make_progress(*, transient: bool = False) -> Progress:
    """Return a configured Rich Progress instance (disabled off-TTY)."""
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=transient,
        disable=not _decoration_enabled(),
    )


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------


def _version_callback(value: bool) -> None:
    if value:
        try:
            from toopdf import __version__
            ver = __version__
        except Exception:
            ver = "0.0.0"
        if json_mode:
            console.print(json.dumps({"name": "toopdf", "version": ver}))
        else:
            console.print(f"[bold green]toopdf[/] version [bold]{ver}[/]")
        raise typer.Exit()


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@app.command("list-tools")
@_handle_error
def list_tools(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug information."),
) -> None:
    """List all available tools."""
    if verbose:
        err_console.print("[dim]Fetching available tools …[/]")

    with Toopdf() as api:
        tools = api.list_tools()

    if not tools:
        tools = sorted(VALID_TOOLS)

    if json_mode:
        _print_json({"tools": tools, "count": len(tools)})
        return

    if not _is_tty():
        # One per line — trivially greppable / pipeable
        for t in tools:
            console.print(t)
        return

    table = Table(
        title="[bold]Available Tools[/]",
        title_style="bold green",
        header_style="bold cyan",
        border_style="bright_blue",
        caption=f"[dim]Total: {len(tools)} tool(s)[/]",
    )
    table.add_column("#", style="dim", width=4, no_wrap=True)
    table.add_column("Name", style="green", no_wrap=True)

    for idx, tool in enumerate(tools, start=1):
        table.add_row(str(idx), tool)

    console.print(table)


@app.command()
@_handle_error
def translate(
    file: str = typer.Argument(
        ...,
        help="Path to the PDF file, or '-' to read from stdin.",
    ),
    from_lang: str = typer.Option(
        "en", "--from", "-f", help="Source language code.", show_default=True,
    ),
    to_lang: str = typer.Option(
        "uz", "--to", "-t", help="Target language code.", show_default=True,
    ),
    output: Optional[str] = typer.Option(
        None, "--output", "-o",
        help="Output file path; '-' writes bytes to stdout "
             "(default: <input>_<lang>.pdf).",
    ),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress status messages."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug information."),
) -> None:
    """Translate a PDF from one language to another."""
    src = _resolve_path(file)

    if output == "-":
        # Stream raw PDF bytes to stdout; keep every message on stderr
        with _materialize(src) as real_src, Toopdf() as api:
            result = api.translate(str(real_src), from_lang=from_lang, to_lang=to_lang)
            data = _result_bytes(result)
            if isinstance(result, Path):
                result.unlink(missing_ok=True)
        sys.stdout.buffer.write(data)
        sys.stdout.flush()
        return

    base_dir = src.parent if str(src) != "-" else Path.cwd()
    out = (
        Path(output).expanduser().resolve()
        if output
        else base_dir / f"{src.stem}_{to_lang}{src.suffix or '.pdf'}"
    )

    if _decoration_enabled() and not quiet:
        console.print(
            Panel(
                f"[bold]File:[/]  {escape(str(src))}\n"
                f"[bold]From:[/]  [green]{from_lang}[/]  →  "
                f"[bold]To:[/]    [green]{to_lang}[/]\n"
                f"[bold]Output:[/] {escape(str(out))}",
                title="[bold]Translate PDF[/]",
                border_style="green",
            )
        )

    started = time.monotonic()
    with _materialize(src) as real_src, Toopdf() as api:
        with _make_progress() as progress:
            progress.add_task("translating", total=None, start=True)
            result = api.translate(str(real_src), from_lang=from_lang, to_lang=to_lang)

    _save_result(result, out)
    elapsed = time.monotonic() - started

    if json_mode:
        _print_json({
            "output": str(out),
            "size": out.stat().st_size,
            "from": from_lang,
            "to": to_lang,
            "elapsed_s": round(elapsed, 2),
        })
        return

    if not quiet:
        _emit_output(out, "Translated PDF")
    if verbose:
        err_console.print(f"[dim]  Source language : {from_lang}[/]")
        err_console.print(f"[dim]  Target language : {to_lang}[/]")
        err_console.print(f"[dim]  Elapsed         : {elapsed:.1f}s[/]")
        err_console.print(f"[dim]  Output size     : {_format_size(out.stat().st_size)}[/]")


CONVERT_EXT_MAP = {
    "pdf-to-word": ".docx",
    "pdf-to-image": ".zip",
    "pdf-to-images": ".zip",
    "pdf-to-text": ".txt",
    "pdf-to-html": ".html",
    "pdf-to-excel": ".xlsx",
    "pdf-to-ppt": ".pptx",
    "pdf-to-pptx": ".pptx",
    "pdf-to-markdown": ".md",
    "pdf-to-csv": ".csv",
    "pdf-to-epub": ".epub",
    "pdf-to-jpg": ".zip",
    "extract-text-from-pdf": ".txt",
}


def _convert_suffix(tool: str) -> str:
    return CONVERT_EXT_MAP.get(tool, f".{tool.rsplit('-', 1)[-1]}")


@app.command()
@_handle_error
def convert(
    tool: str = typer.Argument(
        ..., help="Conversion tool name (e.g. pdf-to-word). Run 'toopdf list-tools'.",
    ),
    file: str = typer.Argument(..., help="Path to the PDF file, or '-' to read from stdin."),
    output: Optional[str] = typer.Option(
        None, "--output", "-o",
        help="Output file path; '-' streams to stdout "
             "(auto-detected from tool if omitted).",
    ),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress status messages."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug information."),
) -> None:
    """Convert a PDF using the specified tool."""
    src = _resolve_path(file)

    known = set(VALID_TOOLS)
    if tool not in known:
        msg = f"Tool '{tool}' is not in the known tool list."
        if json_mode or not _is_tty():
            raise CliError(msg + " Run 'toopdf list-tools' to see all tools.", code=EXIT_USAGE)
        err_console.print(f"[yellow]⚠[/] {msg}")
        if not _confirm("Continue anyway?", default=False):
            raise typer.Exit()

    if _decoration_enabled() and not quiet:
        console.print(
            Panel(
                f"[bold]File:[/] {escape(str(src))}\n"
                f"[bold]Tool:[/] [yellow]{tool}[/]",
                title="[bold]Convert PDF[/]",
                border_style="yellow",
            )
        )

    started = time.monotonic()
    with _materialize(src) as real_src, Toopdf() as api:
        with _make_progress() as progress:
            progress.add_task("converting", total=None, start=True)
            result = api.convert(tool, str(real_src))
    elapsed = time.monotonic() - started

    if output == "-":
        sys.stdout.buffer.write(_result_bytes(result))
        sys.stdout.flush()
        return

    suffix = _convert_suffix(tool)
    base_dir = src.parent if str(src) != "-" else Path.cwd()
    out = Path(output).expanduser().resolve() if output else base_dir / f"{src.stem}{suffix}"

    _save_result(result, out)

    if json_mode:
        _print_json({
            "output": str(out),
            "tool": tool,
            "size": out.stat().st_size,
            "elapsed_s": round(elapsed, 2),
        })
        return

    if not quiet:
        _emit_output(out, "Converted file")
    if verbose:
        err_console.print(f"[dim]  Tool        : {tool}[/]")
        err_console.print(f"[dim]  Elapsed     : {elapsed:.1f}s[/]")
        err_console.print(f"[dim]  Output size : {_format_size(out.stat().st_size)}[/]")


@app.command()
@_handle_error
def upload(
    file: str = typer.Argument(..., help="Path to the PDF file."),
    tool: str = typer.Option(
        "translate", "--tool", "-t", help="Target tool for the upload.", show_default=True,
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug information."),
) -> None:
    """Upload a PDF file for processing."""
    src = _resolve_path(file)
    file_size = src.stat().st_size

    if _decoration_enabled():
        console.print(
            Panel(
                f"[bold]File:[/] {escape(str(src))}\n"
                f"[bold]Size:[/] {_format_size(file_size)}\n"
                f"[bold]Tool:[/] [yellow]{tool}[/]",
                title="[bold]Upload File[/]",
                border_style="blue",
            )
        )

    with Toopdf() as api:
        with _make_progress() as progress:
            task_id = progress.add_task("uploading", total=file_size)
            result = api.upload(str(src), tool=tool)
            progress.update(task_id, completed=file_size)

    file_id = None
    document_id = None
    if isinstance(result, dict):
        file_id = result.get("file_id")
        document_id = result.get("document_id")
    else:
        file_id = getattr(result, "file_id", None)
        document_id = getattr(result, "document_id", None)

    if json_mode:
        _print_json({
            "uploaded": str(src),
            "size": file_size,
            "tool": tool,
            "file_id": file_id,
            "document_id": document_id,
        })
        return

    console.print("[bold green]✓[/] Upload successful!")
    if file_id:
        console.print(f"  [dim]File ID:[/] {file_id}")
    if verbose:
        err_console.print(f"[dim]  Uploaded : {escape(str(src))}[/]")
        err_console.print(f"[dim]  Tool     : {tool}[/]")


@app.command()
@_handle_error
def batch(
    files: List[str] = typer.Argument(
        ..., help="Paths to one or more PDF files (globs expanded by shell).",
    ),
    tool: str = typer.Option(..., "--tool", "-t", help="Tool to apply to every file."),
    output_dir: Optional[str] = typer.Option(
        None, "--output-dir", "-o",
        help="Directory for output files (default: same folder as input).",
    ),
    jobs: int = typer.Option(1, "--jobs", "-j", help="Parallel workers (default 1)."),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress status messages."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug information."),
) -> None:
    """Process multiple PDF files with the specified tool."""
    resolved: list[Path] = []
    bad_files: list[str] = []
    for f in files:
        try:
            resolved.append(_resolve_path(f))
        except CliError as e:
            bad_files.append(f)
            _emit_error(e.message)

    if not resolved:
        raise CliError("No valid files to process.", code=EXIT_USAGE)

    for p in resolved:
        if p.suffix.lower() not in (".pdf",):
            if not quiet:
                err_console.print(f"[yellow]⚠[/] File '[yellow]{escape(str(p))}[/]' may not be a PDF.")

    out_dir = Path(output_dir).expanduser().resolve() if output_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    if _decoration_enabled() and not quiet:
        console.print(
            Panel(
                f"[bold]Files:[/] {len(resolved)} PDF(s)\n"
                f"[bold]Tool:[/]  [yellow]{tool}[/]\n"
                f"[bold]Jobs:[/]  {jobs}\n"
                f"[bold]Output:[/] {escape(str(out_dir or 'Same directory as input'))}",
                title="[bold]Batch Processing[/]",
                border_style="cyan",
            )
        )

    if not _confirm(
        f"Process [bold]{len(resolved)}[/] file(s) with tool '[yellow]{tool}[/]'?"
    ):
        if not quiet:
            console.print("[yellow]⚠[/] Batch operation cancelled.")
        raise typer.Exit()

    # ── Process ────────────────────────────────────────────────────────
    successes: list[tuple[Path, Any]] = []
    failures: list[tuple[Path, str]] = []

    total = len(resolved)
    start_time = time.monotonic()

    def _process_one(api: Toopdf, src: Path) -> Any:
        if tool == "translate":
            return api.translate(str(src))
        return api.convert(tool, str(src))

    if jobs > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        with Toopdf() as api, _make_progress() as progress:
            batch_task = progress.add_task(f"[cyan]Batch: {tool}[/]", total=total)
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                futures = {pool.submit(_process_one, api, s): s for s in resolved}
                for fut in as_completed(futures):
                    src = futures[fut]
                    try:
                        successes.append((src, fut.result()))
                    except Exception as e:  # noqa: BLE001
                        failures.append((src, str(e) or e.__class__.__name__))
                    progress.advance(batch_task)
    else:
        with Toopdf() as api, _make_progress() as progress:
            batch_task = progress.add_task(f"[cyan]Batch: {tool}[/]", total=total)
            for pos, src in enumerate(resolved, start=1):
                progress.update(
                    batch_task,
                    description=f"[cyan]Processing {pos}/{total}: {src.name}[/]",
                )
                try:
                    successes.append((src, _process_one(api, src)))
                except Exception as e:  # noqa: BLE001
                    failures.append((src, str(e) or e.__class__.__name__))
                    if verbose_mode:
                        err_console.print_exception(show_locals=False)
                progress.advance(batch_task)

    elapsed = time.monotonic() - start_time

    # ── Save outputs ───────────────────────────────────────────────────
    written: list[dict] = []
    save_failed: set[int] = set()
    for i, (src, result) in enumerate(successes):
        base_dir = out_dir or src.parent
        out = base_dir / f"{src.stem}_output{src.suffix}"
        try:
            _save_result(result, out)
            written.append({"file": str(src), "output": str(out), "size": out.stat().st_size})
        except Exception as e:  # noqa: BLE001
            failures.append((src, f"save failed: {e}"))
            save_failed.add(i)

    # ── JSON mode ──────────────────────────────────────────────────────
    if json_mode:
        _print_json({
            "ok": not failures,
            "tool": tool,
            "processed": len(successes) - len(save_failed),
            "failed": len(failures),
            "skipped": len(bad_files),
            "elapsed_s": round(elapsed, 2),
            "results": written,
            "errors": [{"file": str(s), "error": m} for s, m in failures],
        })
        if failures:
            raise typer.Exit(code=EXIT_ERROR)
        return

    # ── Results table ──────────────────────────────────────────────────
    if _decoration_enabled():
        console.print()

    if successes and _decoration_enabled():
        tbl = Table(
            title="[bold]Batch Results[/]",
            header_style="bold green",
            border_style="green",
        )
        tbl.add_column("File", style="green", no_wrap=True)
        tbl.add_column("Status", style="bold")
        tbl.add_column("Size", style="dim")

        by_file = {w["file"]: w for w in written}
        for src, _result in successes:
            w = by_file.get(str(src))
            size_str = _format_size(w["size"]) if w else "—"
            status = "[green]✓ Success[/]" if w else "[red]✗ Save failed[/]"
            tbl.add_row(src.name, status, size_str)

        console.print(tbl)

    if failures:
        ftbl = Table(
            title="[bold red]Errors[/]",
            header_style="bold red",
            border_style="red",
        )
        ftbl.add_column("File", style="red", no_wrap=True)
        ftbl.add_column("Error", style="white")
        for src, err in failures:
            ftbl.add_row(src.name, err)
        err_console.print(ftbl)

    # ── Summary bar ────────────────────────────────────────────────────
    if not quiet:
        done = len(successes) - len(save_failed)
        failed = len(failures)
        if done:
            rate = done / elapsed if elapsed > 0 else 0
            console.print(
                f"[bold green]✓[/] Processed [bold]{done}[/]/{total} file(s) "
                f"successfully ([dim]{elapsed:.1f}s, {rate:.1f} files/s[/])."
            )
        if failed:
            err_console.print(f"[bold red]✗[/] {failed} file(s) failed.")
    if failures:
        raise typer.Exit(code=EXIT_ERROR)


@app.command()
@_handle_error
def config(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug information."),
) -> None:
    """Show current configuration and system information."""
    api_status: str = "Unknown"
    tools_count: Optional[int] = None
    error_detail: Optional[str] = None
    try:
        with Toopdf() as api:
            api_status = "connected"
            tools_count = len(api.list_tools())
    except Exception as e:  # noqa: BLE001
        api_status = "disconnected"
        error_detail = str(e)

    info: dict[str, Any] = {
        "api_status": api_status,
        "available_tools": tools_count,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "config_file": str(Path.home() / ".toopdf" / "config.json"),
        "env": {k: v for k, v in os.environ.items() if k.startswith("TOOPDF_")},
    }
    if error_detail:
        info["error"] = error_detail

    if json_mode:
        _print_json(info)
        return

    table = Table(
        title="[bold]Toopdf Configuration[/]",
        title_style="bold blue",
        header_style="bold cyan",
        border_style="bright_blue",
    )
    table.add_column("Setting", style="green", no_wrap=True)
    table.add_column("Value", style="white")

    rows: list[tuple[str, str]] = [
        (
            "API Status",
            "[green]Connected[/]" if api_status == "connected"
            else f"[yellow]Disconnected[/] ([dim]{escape(error_detail or '')}[/])",
        ),
        ("Available Tools", str(tools_count) if tools_count is not None else "N/A"),
        ("Python Version", platform.python_version()),
        ("Platform", platform.platform()),
        (info["config_file"], ""),
    ]
    rows[-1] = ("Config File", info["config_file"])
    for key, val in info["env"].items():
        rows.append((f"Env {key}", val))

    for key, val in rows:
        table.add_row(key, val)

    console.print(table)

    if verbose:
        err_console.print("\n[dim]Debug information:[/]")
        err_console.print(f"[dim]  argv : {' '.join(sys.argv)}[/]")
        err_console.print(f"[dim]  cwd  : {Path.cwd()}[/]")
        err_console.print(f"[dim]  pid  : {os.getpid()}[/]")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", help="Show version and exit.",
        callback=_version_callback, is_eager=True,
    ),
    json_out: bool = typer.Option(
        False, "--json", envvar="TOOPDF_JSON",
        help="Machine-readable JSON on stdout (logs/decorations suppressed).",
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", envvar="TOOPDF_YES",
        help="Non-interactive: answer yes to all confirmations.",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", envvar="TOOPDF_VERBOSE",
        help="Enable verbose / debug logging (stderr).",
    ),
) -> None:
    """Toopdf — PDF processing CLI tool.

    Programmer-friendly global flags: [bold]--json[/], [bold]-y/--yes[/],
    [bold]--verbose[/]. Commands additionally accept [bold]-q/--quiet[/],
    reading from stdin via [bold]-[/] and streaming to stdout via
    [bold]-o -[/]. Exit codes: 0 ok, 1 error, 2 usage, 130 interrupted.
    """
    global verbose_mode, json_mode, assume_yes
    json_mode = json_out
    assume_yes = yes
    verbose_mode = verbose
    if verbose:
        _setup_logging(verbose=True)
        err_console.print("[dim]Verbose mode enabled[/]")


if __name__ == "__main__":
    app()
