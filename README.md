# ContextVault

**Local-first AI Conversation Archive & Knowledge Manager**

ContextVault is a privacy-first toolkit for importing, normalizing, storing, searching, and exporting AI conversation archives. It is designed to preserve personal knowledge independently of any AI platform.

> Early development — Claude and ChatGPT import, local SQLite persistence, FTS5 search, Markdown/HTML/JSON export, the PySide6 desktop archive browser, verified Windows packaging, and initial pre-import diagnostics are implemented. Additional platform adapters and deeper diagnostics remain in progress.

## Current capabilities

- Import Claude and ChatGPT JSON exports with automatic format detection
- Detect identical re-imports using SHA-256 content fingerprints; skip unchanged conversations and report new, updated, and unchanged counts
- Generic JSON conversation import as a fallback
- Normalize conversations into a platform-independent format
- Store conversations and messages in a local SQLite database
- Search message content locally with SQLite FTS5
- Optional local embedding-based semantic search using Sentence Transformers (semantic vectors cached in the local SQLite archive)
- Organize conversations with editable categories and reusable tags
- Filter the desktop archive by source platform, category, or tag
- Curate a local personal knowledge base of decisions, tasks, projects, notes, ideas, and events
- Full-text search knowledge items and track status, importance, and links to source conversations/messages
- Preserve knowledge entries independently from imported conversations; provenance links report when source conversations or messages are missing or changed
- Export to Markdown, standalone HTML, or versioned normalized JSON, with lossless ContextVault JSON re-import
- PySide6 desktop interface for importing, browsing, searching, and exporting
- Pre-import diagnostics for detected/skipped conversations, messages, attachment references, invalid timestamps, and duplicate IDs
- Archive integrity verification for SQLite, foreign keys, full-text indexes, stored attachment hashes/sizes, and optional semantic embedding cache fingerprints/vector dimensions
- Binary attachment storage in SQLite with SHA-256 content addressing, cross-message deduplication, safe export filenames, and MIME/size metadata
- Attachment bytes are included automatically in SQLite backup/restore; stored attachments can be listed and exported independently
- Command-line interface for inspection, import, search, verification, backup, restore, and conversion
- Verified SQLite backup and restore commands using SQLite's online backup API
- No cloud upload; data stays on your machine

## Quick start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

### Build a Windows application bundle

The repository includes a Windows packaging workflow using PyInstaller. To build a portable folder bundle, open the repository's **Actions** tab, select **Build Windows Desktop**, and choose **Run workflow**. After a successful run, download the `ContextVault-Windows` artifact, extract it, and launch `ContextVault.exe`.

The bundle workflow runs the test suite and lint checks before packaging. The generated artifact is a portable application bundle, not an installer.

### Desktop application (Windows, macOS, Linux)

Install the optional desktop dependency and launch the graphical archive manager:

```bash
uv sync --extra desktop --extra dev
uv run contextvault-desktop
```

The desktop app supports background import, recent-conversation browsing with 100-item lazy-loaded pages, full-text search, message viewing, category and tag editing, source/category/tag filters, a personal knowledge manager under Tools, Markdown/HTML/JSON export, attaching local binary files to messages, and exporting stored attachments. The interface includes a persistent language selector for English, Persian, Turkish, French, Spanish, Chinese, and Japanese; Persian switches the application layout to right-to-left, while the other languages use left-to-right layout. The main archive workspace and personal-knowledge dialogs have translated controls, with English fallback for strings not yet translated; imported conversation content is never modified by the interface language. Existing databases are migrated automatically to the current schema version without deleting conversations. Re-importing an identical conversation is a no-op; changed conversations are updated while user-assigned categories and tags are retained. Its default database is stored at `~/.contextvault/archive.sqlite3`. The app does not upload archive data.

```bash
uv sync --extra dev
uv run contextvault inspect path/to/conversations.json  # Read-only diagnostics; does not import data
uv run contextvault import path/to/conversations.json
uv run contextvault search "project planning"
uv sync --extra semantic
uv run contextvault semantic-search "ideas related to project planning"
uv run contextvault ask "What did I decide about project planning?" --model llama3.2
uv run contextvault verify
uv run contextvault attach ./report.pdf --source chatgpt --conversation-id CONVERSATION_ID --message-ordinal 0
uv run contextvault attachments
uv run contextvault export-attachments ./attachments-export
uv run contextvault convert path/to/conversations.json --format markdown --output ./markdown-export
uv run contextvault convert path/to/conversations.json --format html --output ./html-export
uv run contextvault convert path/to/conversations.json --format json --output ./archive.json
uv run pytest
```

By default, the local database is stored at `~/.contextvault/archive.sqlite3`. Override it with `--database`:

```bash
uv run contextvault import path/to/conversations.json --database ./my-archive.sqlite3
uv run contextvault search "meeting notes" --database ./my-archive.sqlite3
```

The `ask` command performs retrieval-augmented Q&A against your archive using semantic search and a local Ollama model. Install Ollama, pull a model (for example `ollama pull llama3.2`), install the `semantic` extra, and ensure Ollama is running locally. Answers cite retrieved excerpts with numbered markers; the archive and model inference remain on your machine. Configure the Ollama endpoint with `--ollama-url` and the context size with `--context-limit`.\n\nThe `search` command supports SQLite FTS5 query syntax. The optional `semantic-search` command compares message meaning using the local `sentence-transformers/all-MiniLM-L6-v2` model; its first run downloads the model, and subsequent runs use cached embeddings. Install the optional dependencies with `uv sync --extra semantic`. Imported conversations are identified by their source platform and external conversation ID. Content fingerprints avoid rewriting identical conversations; changed exports update the matching record without creating duplicates.

Binary files can be added to a specific message with the `attach` command. The archive stores file bytes in SQLite, deduplicates identical content by SHA-256, records MIME type and size, and exports files under content-hash filenames. Each file is limited to 100 MiB by default. These binary files are included in normal archive backups and restores. Platform JSON import currently preserves attachment references/names but does not automatically locate and ingest the original binary files.\n\nJSON export uses a versioned ContextVault schema and preserves normalized message metadata and attachment names. ContextVault can re-import its own JSON format without losing the original source platform or normalized metadata. HTML export creates self-contained files and escapes imported content before rendering.

## Security

Treat imported archives as sensitive. ContextVault processes files locally. Do not commit real conversation exports, credentials, or personal data to source control.

## License

MIT
