import json
import sqlite3
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from contextvault import __version__
from contextvault.diagnostics import inspect_import
from contextvault.exporters.html import export_html
from contextvault.exporters.json_archive import export_json
from contextvault.exporters.markdown import export_markdown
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


@app.command()
def attach(
    file: Path = typer.Argument(..., exists=True, readable=True),
    source: str = typer.Option(..., "--source", help="Source platform, e.g. claude or chatgpt."),
    conversation_id: str = typer.Option(..., "--conversation-id"),
    message_ordinal: int = typer.Option(
        ...,
        "--message-ordinal",
        min=0,
        help="Zero-based message position in the conversation.",
    ),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
) -> None:
    """Store a binary file inside the archive and link it to a message."""
    try:
        added = ArchiveStore(database).add_attachment(
            file, source, conversation_id, message_ordinal
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        console.print(f"[red]Attachment failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    if added:
        console.print(f"[green]Attachment stored:[/green] {file.name}")
    else:
        console.print("[yellow]This file is already attached to that message.[/yellow]")


@app.command("attachments")
def attachments_command(
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    source: str | None = typer.Option(None, "--source"),
    conversation_id: str | None = typer.Option(None, "--conversation-id"),
) -> None:
    """List binary attachments stored in the local archive."""
    if not database.is_file():
        console.print("[yellow]Archive database not found.[/yellow]")
        raise typer.Exit(code=1)
    items = ArchiveStore(database).list_attachments(source, conversation_id)
    if not items:
        console.print("[yellow]No stored binary attachments found.[/yellow]")
        return
    table = Table(title=f"Stored attachments ({len(items)})")
    table.add_column("Platform")
    table.add_column("Conversation ID")
    table.add_column("Message #", justify="right")
    table.add_column("File")
    table.add_column("Size", justify="right")
    table.add_column("SHA-256")
    for item in items:
        table.add_row(
            item.source,
            item.conversation_id,
            str(item.message_ordinal),
            item.original_name,
            str(item.size_bytes),
            item.sha256[:16],
        )
    console.print(table)


@app.command("attachment-references")
def attachment_references_command(
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    source: str | None = typer.Option(None, "--source"),
    conversation_id: str | None = typer.Option(None, "--conversation-id"),
) -> None:
    """Report referenced files and stored binaries that remain unmatched."""
    if not database.is_file():
        console.print("[yellow]Archive database not found.[/yellow]")
        raise typer.Exit(code=1)
    store = ArchiveStore(database)
    references = store.list_attachment_references(source, conversation_id)
    table = Table(title=f"Attachment references ({len(references)})")
    table.add_column("Platform")
    table.add_column("Conversation")
    table.add_column("Message #", justify="right")
    table.add_column("Reference")
    table.add_column("Status")
    table.add_column("Linked", justify="right")
    for item in references:
        table.add_row(
            item.source, item.conversation_id, str(item.message_ordinal),
            item.display_name, item.status, str(item.linked_files),
        )
    console.print(table)
    unmatched = store.list_unmatched_attachments(source, conversation_id)
    if unmatched:
        unmatched_table = Table(title=f"Unmatched stored files ({len(unmatched)})")
        unmatched_table.add_column("Conversation")
        unmatched_table.add_column("Message #", justify="right")
        unmatched_table.add_column("File")
        unmatched_table.add_column("SHA-256")
        for item in unmatched:
            unmatched_table.add_row(
                item.conversation_id, str(item.message_ordinal),
                item.original_name, item.sha256[:16],
            )
        console.print(unmatched_table)
    console.print(
        f"References: {len(references)} · Missing: "
        f"{sum(item.status == 'referenced_missing' for item in references)} · "
        f"Unmatched stored files: {len(unmatched)}"
    )


@app.command("link-attachment")
def link_attachment_command(
    file: Path = typer.Argument(..., exists=True, readable=True),
    source: str = typer.Option(..., "--source"),
    conversation_id: str = typer.Option(..., "--conversation-id"),
    message_ordinal: int = typer.Option(..., "--message-ordinal", min=0),
    reference: str = typer.Option(..., "--reference", help="Exact reference value as shown by attachment-references."),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
) -> None:
    """Store a binary file and link it to an exact archive attachment reference."""
    try:
        added = ArchiveStore(database).link_attachment_to_reference(
            file, source, conversation_id, message_ordinal, reference
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        console.print(f"[red]Reference linking failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(
        "[green]Reference linked.[/green]"
        if added else "[green]Reference link confirmed; file was already stored.[/green]"
    )


@app.command("export-attachments")
def export_attachments_command(
    output_dir: Path = typer.Argument(...),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    source: str | None = typer.Option(None, "--source"),
    conversation_id: str | None = typer.Option(None, "--conversation-id"),
) -> None:
    """Export stored binary attachments to a directory using safe hash-based names."""
    if not database.is_file():
        console.print("[red]Archive database not found.[/red]")
        raise typer.Exit(code=1)
    try:
        files = ArchiveStore(database).export_attachments(
            output_dir, source=source, external_id=conversation_id
        )
    except (OSError, sqlite3.Error) as exc:
        console.print(f"[red]Attachment export failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(
        f"[green]Exported {len(files)} unique attachment file(s) to "
        f"{output_dir.expanduser().resolve()}[/green]"
    )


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


@app.command("semantic-search")
def semantic_search_command(
    query: str = typer.Argument(...),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=500),
    model: str = typer.Option("sentence-transformers/all-MiniLM-L6-v2", "--model"),
) -> None:
    """Search archive messages by meaning using a local embedding model."""
    if not database.exists():
        console.print("[yellow]Archive database not found. Run 'contextvault import' first.[/yellow]")
        raise typer.Exit(code=1)
    try:
        from contextvault.semantic import semantic_search

        results = semantic_search(database, query, limit=limit, model_name=model)
    except ImportError as exc:
        console.print("[red]Semantic search dependencies missing.[/red] Install with: uv sync --extra semantic")
        raise typer.Exit(code=2) from exc
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        console.print(f"[red]Semantic search failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    if not results:
        console.print("[yellow]No semantically related messages found.[/yellow]")
        return
    table = Table(title=f"Semantic search results ({len(results)})")
    table.add_column("Platform")
    table.add_column("Conversation")
    table.add_column("Role")
    table.add_column("Message", max_width=80)
    for result in results:
        table.add_row(result.source, result.title, result.role, " ".join(result.content.split())[:240])
    console.print(table)


@app.command("ask")
def ask(
    question: str = typer.Argument(...),
    database: Path = typer.Option(DEFAULT_DATABASE, "--database", "-d"),
    embedding_model: str = typer.Option(
        "sentence-transformers/all-MiniLM-L6-v2", "--embedding-model"
    ),
    llm_model: str = typer.Option("llama3.2", "--model"),
    ollama_url: str = typer.Option("http://127.0.0.1:11434", "--ollama-url"),
    limit: int = typer.Option(8, "--context-limit", min=1, max=20),
) -> None:
    """Answer questions from archive content using local semantic retrieval + Ollama."""
    if not database.exists():
        console.print("[yellow]Archive database not found. Run 'contextvault import' first.[/yellow]")
        raise typer.Exit(code=1)
    try:
        from contextvault.qa import ask_archive

        answer = ask_archive(
            database, question, embedding_model=embedding_model,
            llm_model=llm_model, ollama_url=ollama_url, limit=limit,
        )
    except ImportError as exc:
        console.print(
            "[red]Semantic dependencies missing.[/red] Install with: uv sync --extra semantic"
        )
        raise typer.Exit(code=2) from exc
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        console.print(f"[red]Archive Q&A failed:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    console.print(answer)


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
