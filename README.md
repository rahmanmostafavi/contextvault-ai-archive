# ContextVault

**Local-first AI Conversation Archive & Knowledge Manager**

ContextVault is a privacy-first toolkit for importing, normalizing, searching, and exporting AI conversation archives. It is designed to preserve personal knowledge independently of any AI platform.

> Early development — platform importers are implemented; persistence, search, desktop UI, and broader export formats remain in progress.

## Planned capabilities

- Import Claude and ChatGPT JSON exports with automatic format detection
- Generic JSON conversation import as a fallback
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
uv run contextvault inspect path/to/conversations.json
uv run contextvault convert path/to/conversations.json --output ./archive
uv run pytest
```

## Security

Treat imported archives as sensitive. ContextVault processes files locally. Do not commit real conversation exports, credentials, or personal data to source control.

## License

MIT
