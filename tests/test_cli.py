import json
from pathlib import Path

from typer.testing import CliRunner

from contextvault.cli import app


def test_cli_import_then_search(tmp_path: Path) -> None:
    source = tmp_path / "chatgpt.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "conversation-1",
                    "title": "CLI integration",
                    "mapping": {
                        "message-1": {
                            "message": {
                                "author": {"role": "assistant"},
                                "content": {
                                    "content_type": "text",
                                    "parts": ["A distinctive searchable phrase."],
                                },
                                "create_time": 1,
                            }
                        }
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    database = tmp_path / "archive.sqlite3"
    runner = CliRunner()

    imported = runner.invoke(
        app, ["import", str(source), "--database", str(database)]
    )
    assert imported.exit_code == 0, imported.output
    assert "1 new, 0 updated, 0 unchanged" in imported.output

    searched = runner.invoke(
        app, ["search", "distinctive", "--database", str(database)]
    )
    assert searched.exit_code == 0, searched.output
    assert "CLI integration" in searched.output
    assert "distinctive searchable phrase" in searched.output



def test_cli_backup_and_restore(tmp_path: Path) -> None:
    source = tmp_path / "source.json"
    source.write_text(
        json.dumps(
            [{
                "id": "backup-conversation",
                "title": "Backup round trip",
                "mapping": {
                    "message-1": {
                        "message": {
                            "author": {"role": "user"},
                            "content": {
                                "content_type": "text",
                                "parts": ["Backup preserves this message."],
                            },
                            "create_time": 1,
                        }
                    }
                },
            }]
        ),
        encoding="utf-8",
    )
    database = tmp_path / "archive.sqlite3"
    backup_file = tmp_path / "archive-backup.sqlite3"
    restored = tmp_path / "restored.sqlite3"
    runner = CliRunner()

    imported = runner.invoke(app, ["import", str(source), "--database", str(database)])
    assert imported.exit_code == 0, imported.output

    backed_up = runner.invoke(
        app, ["backup", str(backup_file), "--database", str(database)]
    )
    assert backed_up.exit_code == 0, backed_up.output
    assert backup_file.is_file()

    restored_result = runner.invoke(
        app, ["restore", str(backup_file), "--database", str(restored)]
    )
    assert restored_result.exit_code == 0, restored_result.output
    assert "restored and verified" in restored_result.output

    searched = runner.invoke(
        app, ["search", "preserves", "--database", str(restored)]
    )
    assert searched.exit_code == 0, searched.output
    assert "Backup round trip" in searched.output
