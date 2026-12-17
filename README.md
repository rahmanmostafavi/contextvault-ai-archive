# ContextVault

**Local-first AI Conversation Archive & Knowledge Manager**

ContextVault is a privacy-first toolkit for importing, normalizing, searching, and exporting AI conversation archives. It is designed to preserve personal knowledge independently of any AI platform.

> Early development — this starter foundation is not yet a production-ready release.

## Planned capabilities

- Import conversation exports from AI platforms (starting with Claude and ChatGPT)
- Normalize conversations into a platform-independent format
- Export conversations to Markdown, JSON, and HTML
- Search and browse archives locally
- SQLite-backed archive with full-text search
- Desktop interface (PySide6) and command-line interface
- Import diagnostics and integrity reports
- No cloud upload; data stays on your machine

## Quick start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev
uv run contextvault inspect path/to/export.json
uv run contextvault convert path/to/export.json --output ./archive
uv run pytest
```

## Security

Treat imported archives as sensitive. ContextVault processes files locally. Do not commit real conversation exports, credentials, or personal data to source control.

## License

MIT
