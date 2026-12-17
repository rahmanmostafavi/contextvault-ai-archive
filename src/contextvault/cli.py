import json
import sqlite3
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from contextvault import __version__
from contextvault.exporters.html import export_html
from contextvault.exporters.json_archive import export_json
from contextvault.exporters.markdown import export_markdown
from contextvault.diagnostics import inspect_import
from contextvault.importers import import_archive
from contextvault.storage import ArchiveStore

app = typer.Typer(help="Local-first AI conversation archive toolkit.")
console = Console()
DEFAULT_DATABASE = Path.home() / ".contextvault" / "archive.sqlite3"


@app.callback()
def main(version: bool = typer.Option(False, "--version", help="Show version and exit")) -> None:
    if version:
        console.print(f"ContextVault {__version__}")
        raise typer.Exit()


@app.command()
def inspect(input_file: Path = typer.Argument(..., exists=True, readable=True)) -> None:
    """Preview an export and report records the importer can detect."""
    try:
        report = inspect_import(input_file)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError, TypeError, ValueError) as exc:
        console.print(f"[red]Could not inspect input:[/red] {exc}")
        raise typer.Exit(code=2) from exc

    table = Table(title=f"Import diagnostics: {input_file.name}")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Detected source", report.source)
    table.add_row("Input conversations", str(report.input_conversations))
    table.add_row("Detected conversations", str(report.detected_conversations))
    table.add_row("Skipped conversations", str(report.skipped_conversations))
    table.add_row("Detected messages", str(report.detected_messages))
    table.add_row("Attachment references", str(report.attachments))
    table.add_row("Invalid timestamps", str(report.invalid_timestamps))
    table.add_row("Duplicate conversation IDs", str(report.duplicate_ids))
    console.print(table)
    for warning in report.warnings:
        console.print(f"[yellow]Warning:[/yellow] {warning}")


@app.command("import")
def import_archive_command(
    input_file: Path = typer.Argument(..., exists=True, readable=True),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
) -> None:
    """Import a Claude or ChatGPT JSON export into the local SQLite archive."""
    try:
        conversations = import_archive(input_file)
        store = ArchiveStore(database)
        summary = store.import_conversations(conversations)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError, TypeError, sqlite3.Error) as exc:
        console.print(f"[red]Import failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    conversation_count, message_count = store.counts()
    console.print(
        f"[green]Import complete: {summary.added} new, {summary.updated} updated, "
        f"{summary.unchanged} unchanged.[/green] "
        f"Archive now contains {conversation_count} conversations and "
        f"{message_count} messages. Database: {database.resolve()}"
    )


@app.command()
def backup(
    output: Path = typer.Argument(...),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    force: bool = typer.Option(False, "--force", help="Replace an existing backup file."),
) -> None:
    """Create a consistent, verified backup of the local archive."""
    if not database.is_file():
        console.print("[red]Archive database not found.[/red]")
        raise typer.Exit(code=1)
    try:
        destination = ArchiveStore(database).backup_to(output, overwrite=force)
    except (OSError, ValueError, sqlite3.Error) as exc:
        console.print(f"[red]Backup failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(f"[green]Backup created and verified:[/green] {destination}")


@app.command()
def restore(
    backup_file: Path = typer.Argument(..., exists=True, readable=True),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    force: bool = typer.Option(False, "--force", help="Replace an existing archive database."),
) -> None:
    """Restore a verified ContextVault backup into the selected database path."""
    try:
        destination = ArchiveStore.restore_from(
            backup_file, database, overwrite=force
        )
        issues = ArchiveStore(destination).verify()
        if issues:
            raise sqlite3.DatabaseError("; ".join(issues))
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as exc:
        console.print(f"[red]Restore failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(f"[green]Archive restored and verified:[/green] {destination}")


@app.command()
def search(
    query: str = typer.Argument(...),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=500),
) -> None:
    """Search imported conversation messages with SQLite full-text search."""
    if not database.exists():
        console.print("[yellow]Archive database not found. Run 'contextvault import' first.[/yellow]")
        raise typer.Exit(code=1)
    try:
        results = ArchiveStore(database).search(query, limit=limit)
    except sqlite3.OperationalError as exc:
        console.print(f"[red]Invalid search query:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    if not results:
        console.print("[yellow]No matching messages found.[/yellow]")
        return
    table = Table(title=f"Search results ({len(results)})")
    table.add_column("Platform")
    table.add_column("Conversation")
    table.add_column("Role")
    table.add_column("Message", max_width=80)
    for result in results:
        excerpt = " ".join(result.content.split())
        table.add_row(result.source, result.title, result.role, excerpt[:240])
    console.print(table)


@app.command()
def verify(
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
) -> None:
    """Verify SQLite integrity, foreign keys, and full-text index consistency."""
    if not database.exists():
        console.print("[red]Archive database not found.[/red]")
        raise typer.Exit(code=1)
    try:
        issues = ArchiveStore(database).verify()
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        console.print(f"[red]Verification failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    if issues:
        for issue in issues:
            console.print(f"[red]• {issue}[/red]")
        raise typer.Exit(code=2)
    console.print("[green]Archive integrity verified. No issues found.[/green]")


@app.command()
def convert(
    input_file: Path = typer.Argument(..., exists=True, readable=True),
    output: Path = typer.Option(Path("contextvault-export"), "--output", "-o"),
    output_format: str = typer.Option(
        "markdown",
        "--format",
        help="Output format: markdown, html, or json.",
        case_sensitive=False,
    ),
) -> None:
    """Convert detected conversations to Markdown, standalone HTML, or normalized JSON."""
    try:
        conversations = import_archive(input_file)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError, TypeError) as exc:
        console.print(f"[red]Could not read input:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    if not conversations:
        console.print("[yellow]No conversations were detected by the platform importer.[/yellow]")
        raise typer.Exit(code=1)
    normalized_format = output_format.lower()
    if normalized_format == "markdown":
        export_markdown(conversations, output)
        destination = output
    elif normalized_format == "html":
        export_html(conversations, output)
        destination = output
    elif normalized_format == "json":
        target = output if output.suffix.lower() == ".json" else output.with_suffix(".json")
        export_json(conversations, target)
        destination = target
    else:
        console.print("[red]Unsupported format. Choose markdown, html, or json.[/red]")
        raise typer.Exit(code=2)
    console.print(
        f"[green]Exported {len(conversations)} conversations to "
        f"{destination.resolve()}[/green]"
    )


if __name__ == "__main__":
    app()
