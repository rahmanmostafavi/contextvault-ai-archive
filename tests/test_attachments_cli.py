import json
from pathlib import Path

from typer.testing import CliRunner

from contextvault.cli import app


def test_cli_attach_list_and_export_binary_file(tmp_path: Path) -> None:
    source = tmp_path / "chatgpt.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "attachment-conversation",
                    "title": "CLI attachment",
                    "mapping": {
                        "message-1": {
                            "message": {
                                "author": {"role": "user"},
                                "content": {
                                    "content_type": "text",
                                    "parts": ["Please retain this file."],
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

    attachment = tmp_path / "evidence.txt"
    attachment.write_text("binary payload", encoding="utf-8")
    attached = runner.invoke(
        app,
        [
            "attach",
            str(attachment),
            "--source",
            "chatgpt",
            "--conversation-id",
            "attachment-conversation",
            "--message-ordinal",
            "0",
            "--database",
            str(database),
        ],
    )
    assert attached.exit_code == 0, attached.output
    assert "Attachment stored" in attached.output

    listed = runner.invoke(app, ["attachments", "--database", str(database)])
    assert listed.exit_code == 0, listed.output
    assert "evidence.txt" in listed.output

    output_dir = tmp_path / "attachments-export"
    exported = runner.invoke(
        app,
        ["export-attachments", str(output_dir), "--database", str(database)],
    )
    assert exported.exit_code == 0, exported.output
    files = list(output_dir.iterdir())
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8") == "binary payload"
