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

def build_prompt(question: str, matches: list) -> str:
    """Build a grounded prompt while treating retrieved archive text as untrusted data."""
    excerpts = [
        {
            "citation": index,
            "source": item.source,
            "conversation_id": item.conversation_id,
            "title": item.title,
            "role": item.role,
            "content": item.content,
        }
        for index, item in enumerate(matches, start=1)
    ]
    prompt = build_prompt(question, matches)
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
