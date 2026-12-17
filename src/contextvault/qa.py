"""Grounded archive Q&A using a local Ollama model and semantic retrieval."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen



def invalid_citations(answer: str, retrieved_count: int) -> list[int]:
    """Return citation numbers that do not map to retrieved excerpts."""
    cited = {int(number) for number in re.findall(r"(?<!\w)\[(\d+)\]", answer)}
    return sorted(number for number in cited if number < 1 or number > retrieved_count)


def ask_archive(
    database: Path,
    question: str,
    *,
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
    llm_model: str = "llama3.2",
    ollama_url: str = "http://127.0.0.1:11434",
    limit: int = 8,
    timeout: int = 180,
) -> str:
    """Answer from retrieved archive excerpts using a local Ollama server."""
    if not question.strip():
        raise ValueError("Question cannot be empty.")
    if not 1 <= limit <= 20:
        raise ValueError("Context limit must be between 1 and 20.")
    from contextvault.semantic import semantic_search

    matches = semantic_search(database, question, limit=limit, model_name=embedding_model)
    if not matches:
        return "No relevant archive messages were retrieved; no answer can be grounded."
    context = "\n\n".join(
        f"[{i}] source={item.source}; conversation={item.conversation_id}; "
        f"title={item.title!r}; role={item.role}\n{item.content}"
        for i, item in enumerate(matches, start=1)
    )
    prompt = (
        "Answer the user's question using only the archive excerpts below. "
        "If the excerpts do not contain enough evidence, say so explicitly. "
        "Cite supporting excerpts inline as [1], [2], etc. Do not invent facts.\n\n"
        f"ARCHIVE EXCERPTS:\n{context}\n\nQUESTION: {question}"
    )
    endpoint = ollama_url.rstrip("/") + "/api/generate"
    payload = json.dumps(
        {"model": llm_model, "prompt": prompt, "stream": False},
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(endpoint, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"Ollama returned HTTP {exc.code}. Check model/server settings.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"Cannot reach local Ollama at {ollama_url}. Start Ollama and pull model '{llm_model}'."
        ) from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ollama returned invalid JSON.") from exc
    answer = data.get("response")
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("Ollama response did not contain an answer.")
    answer = answer.strip()
    invalid = invalid_citations(answer, len(matches))
    if invalid:
        markers = ", ".join(f"[{number}]" for number in invalid)
        answer += f"\n\nWarning: the model produced invalid citation marker(s): {markers}."
    return answer
