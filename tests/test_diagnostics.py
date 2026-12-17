import json
from pathlib import Path

from typer.testing import CliRunner

from contextvault.cli import app
from contextvault.diagnostics import inspect_import


def test_inspect_import_reports_skips_dates_attachments_and_duplicate_ids(
    tmp_path: Path,
) -> None:
    source = tmp_path / "claude-export.json"
    source.write_text(
        json.dumps(
            [
                {
                    "uuid": "duplicate-id",
                    "name": "Valid conversation",
                    "created_at": "not-a-date",
                    "chat_messages": [
                        {
                            "sender": "human",
                            "text": "A message with an attachment.",
                            "created_at": "also-not-a-date",
                            "attachments": [{"file_name": "notes.pdf"}],
                        }
                    ],
                },
                {
                    "uuid": "duplicate-id",
                    "name": "Skipped conversation",
                    "messages": [],
                },
            ]
        ),
        encoding="utf-8",
    )

    report = inspect_import(source)

    assert report.source == "claude"
    assert report.input_conversations == 2
    assert report.detected_conversations == 1
    assert report.skipped_conversations == 1
    assert report.detected_messages == 1
    assert report.attachments == 1
    assert report.invalid_timestamps == 2
    assert report.duplicate_ids == 1
    assert len(report.warnings) == 4


def test_cli_inspect_displays_diagnostic_metrics(tmp_path: Path) -> None:
    source = tmp_path / "chatgpt-export.json"
    source.write_text(
        json.dumps(
            [
                {
                    "id": "conversation-1",
                    "title": "Diagnostic preview",
                    "mapping": {
                        "message-1": {
                            "message": {
                                "author": {"role": "user"},
                                "content": {
                                    "content_type": "text",
                                    "parts": ["Preview without importing."],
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

    result = CliRunner().invoke(app, ["inspect", str(source)])

    assert result.exit_code == 0, result.output
    assert "Input conversations" in result.output
    assert "Detected messages" in result.output
    assert "Duplicate conversation IDs" in result.output
