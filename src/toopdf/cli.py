"""
CLI interface for Toopdf — PDF processing tool.

Provides beautiful terminal output using Rich,
interactive prompts, and progress bars for PDF operations.
"""

from __future__ import annotations

import logging
import os
import platform
import time
from pathlib import Path
from typing import List, Optional

from importlib.metadata import version as _importlib_version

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

from toopdf.client import Toopdf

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

console = Console()
err_console = Console(stderr=True)
verbose_mode: bool = False

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def _setup_logging(verbose: bool) -> None:
    """Configure the root logger."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


class CliError(Exception):
    """A recognised, user-facing error that should not produce a traceback."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def _handle_error(func):
    """Decorator: catch exceptions and print user-friendly messages."""

    from functools import wraps

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except typer.Exit:
            raise
        except CliError as e:
            err_console.print(f"[red]✗[/] {e.message}")
            raise typer.Exit(code=1)
        except Exception as e:
            if verbose_mode:
                err_console.print_exception(show_locals=True)
            err_console.print(f"[red]✗[/] [bold]Error:[/] {escape(str(e))}")
            raise typer.Exit(code=1)

    return wrapper


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _resolve_path(path: str) -> Path:
    """Resolve *path* and validate it is an existing file."""
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise CliError(f"File not found: [bold]{escape(str(p))}[/]")
    if not p.is_file():
        raise CliError(f"Not a file: [bold]{escape(str(p))}[/]")
    return p


def _format_size(size_bytes: int) -> str:
    """Human-readable file size."""
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"


def _write_result(result, target: Path) -> None:
    """Write the API result (bytes / object with .content) to *target*."""
    if isinstance(result, bytes):
        target.write_bytes(result)
    elif isinstance(result, dict) and "content" in result:
        target.write_bytes(result["content"])
    elif hasattr(result, "content") and result.content is not None:
        content = result.content
        if isinstance(content, str):
            target.write_text(content)
        else:
            target.write_bytes(content)
    else:
        target.write_bytes(str(result).encode())


def _make_progress(*, transient: bool = False) -> Progress:
    """Return a configured Rich Progress instance."""
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=transient,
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
        console.print(f"[bold green]toopdf[/] version [bold]{ver}[/]")
        raise typer.Exit()


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


@app.command()
@_handle_error
def list_tools(
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show debug information."
    ),
) -> None:
    """List all available tools in a rich table."""
    if verbose:
        console.print("[dim]Fetching available tools …[/]")

    with Toopdf() as api:
        tools = api.list_tools()

    if not tools:
        console.print("[yellow]⚠[/] No tools found.")
        raise typer.Exit()

    table = Table(
        title="[bold]Available Tools[/]",
        title_style="bold green",
        header_style="bold cyan",
        border_style="bright_blue",
        caption=f"[dim]Total: {len(tools)} tool(s)[/]",
    )
    table.add_column("#", style="dim", width=4, no_wrap=True)
    table.add_column("Name", style="green", no_wrap=True)
    table.add_column("Name", style="green", no_wrap=True)

    for idx, tool in enumerate(tools, start=1):
        table.add_row(str(idx), tool)

    console.print(table)


@app.command()
@_handle_error
def translate(
    file: str = typer.Argument(
        ...,
        help="Path to the PDF file.",
        exists=True,
        readable=True,
    ),
    from_lang: str = typer.Option(
        "en",
        "--from",
        "-f",
        help="Source language code.",
        show_default=True,
    ),
    to_lang: str = typer.Option(
        "uz",
        "--to",
        "-t",
        help="Target language code.",
        show_default=True,
    ),
    output: Optional[str] = typer.Option(
        None,
        "--output",
        "-o",
        help="Output file path (default: <input>_<lang>.pdf).",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show debug information."
    ),
) -> None:
    """Translate a PDF from one language to another."""
    src = _resolve_path(file)
    out = (
        Path(output)
        if output
        else src.parent / f"{src.stem}_{to_lang}{src.suffix}"
    )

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

    with Toopdf() as api:
        with _make_progress() as progress:
            progress.add_task("translating", total=None, start=True)
            result_path = api.translate(str(src), from_lang=from_lang, to_lang=to_lang)

    # result_path is already a Path to the translated file
    if isinstance(result_path, Path) and result_path.exists():
        import shutil
        shutil.copy(result_path, out)
        if out != result_path:
            result_path.unlink(missing_ok=True)
        console.print(f"[bold green]✓[/] Translated PDF saved to [bold]{escape(str(out))}[/]")
    else:
        _write_result(result_path, out)
        console.print(f"[bold green]✓[/] Translated PDF saved to [bold]{escape(str(out))}[/]")

    if verbose:
        console.print(f"[dim]  Source language : {from_lang}[/]")
        console.print(f"[dim]  Target language : {to_lang}[/]")
        console.print(f"[dim]  Output size     : {_format_size(out.stat().st_size)}[/]")


@app.command()
@_handle_error
def convert(
    tool: str = typer.Argument(
        ...,
        help="Conversion tool name (e.g. [italic]pdf-to-word[/]).",
    ),
    file: str = typer.Argument(
        ...,
        help="Path to the PDF file.",
        exists=True,
        readable=True,
    ),
    output: Optional[str] = typer.Option(
        None,
        "--output",
        "-o",
        help="Output file path (auto-detected from tool if omitted).",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show debug information."
    ),
) -> None:
    """Convert a PDF using the specified tool."""
    src = _resolve_path(file)

    console.print(
        Panel(
            f"[bold]File:[/] {escape(str(src))}\n"
            f"[bold]Tool:[/] [yellow]{tool}[/]",
            title="[bold]Convert PDF[/]",
            border_style="yellow",
        )
    )

    with Toopdf() as api:
        # Friendly warning if tool name looks unknown
        available_tools = api.list_tools()
        known = set(available_tools)
        if tool not in known:
            console.print(
                f"[yellow]⚠[/] Tool '[yellow]{escape(tool)}[/]' may not be "
                f"available. Run '[bold]toopdf list[/]' to see all tools."
            )
            proceed = Confirm.ask("Continue anyway?", default=False)
            if not proceed:
                raise typer.Exit()

        with _make_progress() as progress:
            progress.add_task("converting", total=None, start=True)
            result = api.convert(tool, str(src))

    # Derive output extension from tool name
    ext_map = {
        "pdf-to-word": ".docx",
        "pdf-to-image": ".zip",
        "pdf-to-text": ".txt",
        "pdf-to-html": ".html",
        "pdf-to-excel": ".xlsx",
        "pdf-to-pptx": ".pptx",
        "pdf-to-markdown": ".md",
        "pdf-to-csv": ".csv",
        "pdf-to-epub": ".epub",
        "pdf-to-images": ".zip",
    }
    suffix = ext_map.get(tool, f".{tool.rsplit('-', 1)[-1]}")
    out = Path(output) if output else src.parent / f"{src.stem}{suffix}"

    _write_result(result, out) if not (isinstance(result, Path) and result.exists()) else None
    if isinstance(result, Path) and result.exists():
        import shutil
        shutil.copy(result, out)
    console.print(f"[bold green]✓[/] Converted file saved to [bold]{escape(str(out))}[/]")

    if verbose:
        console.print(f"[dim]  Tool        : {tool}[/]")
        console.print(f"[dim]  Output size : {_format_size(out.stat().st_size)}[/]")


@app.command()
@_handle_error
def upload(
    file: str = typer.Argument(
        ...,
        help="Path to the PDF file.",
        exists=True,
        readable=True,
    ),
    tool: str = typer.Option(
        "translate",
        "--tool",
        "-t",
        help="Target tool for the upload.",
        show_default=True,
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show debug information."
    ),
) -> None:
    """Upload a PDF file for processing."""
    src = _resolve_path(file)
    file_size = src.stat().st_size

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
            # The library call performs the real upload; we advance the bar
            # after the fact so the user sees a complete bar.
            result = api.upload(str(src), tool=tool)
            progress.update(task_id, completed=file_size)

    console.print("[bold green]✓[/] Upload successful!")

    file_id = None
    if hasattr(result, "file_id"):
        file_id = result.file_id
    elif isinstance(result, dict):
        file_id = result.get("file_id")

    if file_id:
        console.print(f"  [dim]File ID:[/] {file_id}")

    if verbose:
        console.print(f"[dim]  Uploaded : {escape(str(src.name) if hasattr(src, 'name') else src)}[/]")
        console.print(f"[dim]  Tool     : {tool}[/]")


@app.command()
@_handle_error
def batch(
    files: List[str] = typer.Argument(
        ...,
        help="Paths to one or more PDF files.",
    ),
    tool: str = typer.Option(
        ...,
        "--tool",
        "-t",
        help="Tool to apply to every file.",
    ),
    output_dir: Optional[str] = typer.Option(
        None,
        "--output-dir",
        "-o",
        help="Directory for output files (default: same folder as input).",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show debug information."
    ),
) -> None:
    """Process multiple PDF files with the specified tool."""
    # Resolve all input paths first
    resolved: list[Path] = []
    for f in files:
        try:
            resolved.append(_resolve_path(f))
        except CliError as e:
            err_console.print(f"[red]✗[/] {e.message}")

    if not resolved:
        raise CliError("No valid files to process.")

    # Warn about non-PDF extensions
    for p in resolved:
        if p.suffix.lower() not in (".pdf",):
            console.print(
                f"[yellow]⚠[/] File '[yellow]{escape(str(p))}[/]' may not "
                f"be a PDF (expected .pdf extension)."
            )

    out_dir = Path(output_dir).expanduser().resolve() if output_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    console.print(
        Panel(
            f"[bold]Files:[/] {len(resolved)} PDF(s)\n"
            f"[bold]Tool:[/]  [yellow]{tool}[/]\n"
            f"[bold]Output:[/] {escape(str(out_dir or 'Same directory as input'))}",
            title="[bold]Batch Processing[/]",
            border_style="cyan",
        )
    )

    confirmed = Confirm.ask(
        f"Process [bold]{len(resolved)}[/] file(s) with tool "
        f"'[yellow]{tool}[/]'?",
        default=True,
    )
    if not confirmed:
        console.print("[yellow]⚠[/] Batch operation cancelled.")
        raise typer.Exit()

    # ── Process ────────────────────────────────────────────────────────
    successes: list[tuple[Path, object]] = []
    failures: list[tuple[Path, str]] = []

    total = len(resolved)
    start_time = time.monotonic()

    with Toopdf() as api:
        with _make_progress() as progress:
            batch_task = progress.add_task(
                f"[cyan]Batch: {tool}[/]", total=total
            )

            for pos, src in enumerate(resolved, start=1):
                progress.update(
                    batch_task,
                    description=f"[cyan]Processing {pos}/{total}: {src.name}[/]",
                )

                try:
                    if tool == "translate":
                        result = api.translate(str(src))
                    else:
                        result = api.convert(tool, str(src))
                    successes.append((src, result))
                except Exception as e:
                    msg = str(e) or e.__class__.__name__
                    failures.append((src, msg))
                    if verbose_mode:
                        err_console.print_exception(show_locals=True)

                progress.advance(batch_task)

    elapsed = time.monotonic() - start_time

    # ── Results table ──────────────────────────────────────────────────
    console.print()

    if successes:
        tbl = Table(
            title="[bold]Batch Results[/]",
            header_style="bold green",
            border_style="green",
        )
        tbl.add_column("File", style="green", no_wrap=True)
        tbl.add_column("Status", style="bold")
        tbl.add_column("Size", style="dim")

        for src, _result in successes:
            # Determine where the output was (or would be) written
            out_path = (
                out_dir / f"{src.stem}_output{src.suffix}"
                if out_dir
                else src.parent / f"{src.stem}_output{src.suffix}"
            )
            size_str = _format_size(out_path.stat().st_size) if out_path.exists() else "—"
            tbl.add_row(src.name, "[green]✓ Success[/]", size_str)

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
    console.print()
    done = len(successes)
    failed = len(failures)

    if done:
        rate = done / elapsed if elapsed > 0 else 0
        console.print(
            f"[bold green]✓[/] Processed [bold]{done}[/]/{total} file(s) "
            f"successfully "
            f"([dim]{elapsed:.1f}s, {rate:.1f} files/s[/])."
        )
    if failed:
        err_console.print(f"[bold red]✗[/] {failed} file(s) failed.")


@app.command()
@_handle_error
def config(
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Show debug information."
    ),
) -> None:
    """Show current configuration and system information."""
    # Probe API connectivity
    api_status: str = "Unknown"
    tools_count: str = "N/A"
    try:
        with Toopdf() as api:
            api_status = "[green]Connected[/]"
            tools_count = str(len(api.list_tools()))
    except Exception as e:
        api_status = f"[yellow]Disconnected[/] ([dim]{escape(str(e))}[/])"

    table = Table(
        title="[bold]Toopdf Configuration[/]",
        title_style="bold blue",
        header_style="bold cyan",
        border_style="bright_blue",
    )
    table.add_column("Setting", style="green", no_wrap=True)
    table.add_column("Value", style="white")

    rows: list[tuple[str, str]] = [
        ("API Status", api_status),
        ("Available Tools", tools_count),
        ("Python Version", platform.python_version()),
        ("Platform", platform.platform()),
        ("Config File", str(Path.home() / ".toopdf" / "config.json")),
    ]

    try:
        rich_ver = _importlib_version("rich")
    except Exception:
        rich_ver = "—"
    rows.append(("Rich Version", rich_ver))

    # Typer version is not always exposed as __version__
    try:
        import typer as _typer_mod

        tv = getattr(_typer_mod, "__version__", "—")
    except ImportError:
        tv = "—"
    rows.append(("Typer Version", tv))

    for key, val in rows:
        table.add_row(key, val)

    console.print(table)

    if verbose:
        console.print("\n[dim]Debug information:[/]")
        console.print(f"[dim]  argv : {' '.join(__import__('sys').argv)}[/]")
        console.print(f"[dim]  cwd  : {Path.cwd()}[/]")
        console.print(f"[dim]  pid  : {os.getpid()}[/]")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        help="Enable verbose / debug logging.",
    ),
) -> None:
    """Toopdf — PDF processing CLI tool."""
    global verbose_mode
    verbose_mode = verbose
    if verbose:
        _setup_logging(verbose=True)
        console.print("[dim]Verbose mode enabled[/]")


if __name__ == "__main__":
    app()
