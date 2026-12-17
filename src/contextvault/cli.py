import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from contextvault import __version__
from contextvault.exporters.markdown import export_markdown
from contextvault.importers import import_archive

app = typer.Typer(help="Local-first AI conversation archive toolkit.")
console = Console()


@app.callback()
def main(version: bool = typer.Option(False, "--version", help="Show version and exit")) -> None:
    if version:
        console.print(f"ContextVault {__version__}")
        raise typer.Exit()


@app.command()
def inspect(input_file: Path = typer.Argument(..., exists=True, readable=True)) -> None:
    """Preview a JSON export and summarize conversations detected by the platform importer."""
    try:
        conversations = import_archive(input_file)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        console.print(f"[red]Could not read input:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    table = Table(title=f"Import preview: {input_file.name}")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Detected conversations", str(len(conversations)))
    table.add_row("Detected messages", str(sum(len(c.messages) for c in conversations)))
    table.add_row("Titles", ", ".join(c.title for c in conversations[:5]) or "—")
    console.print(table)


@app.command()
def convert(
    input_file: Path = typer.Argument(..., exists=True, readable=True),
    output: Path = typer.Option(Path("contextvault-export"), "--output", "-o"),
) -> None:
    """Convert detected conversations from JSON to Markdown files."""
    try:
        conversations = import_archive(input_file)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        console.print(f"[red]Could not read input:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    if not conversations:
        console.print("[yellow]No conversations were detected by the generic importer.[/yellow]")
        raise typer.Exit(code=1)
    written = export_markdown(conversations, output)
    console.print(f"[green]Exported {len(written)} conversations to {output.resolve()}[/green]")


if __name__ == "__main__":
    app()
