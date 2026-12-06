"""LLM backends: Ollama and any OpenAI-compatible chat-completions endpoint.

Both use only the standard library, so the package has a single runtime dependency (sqlglot).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

from governed_text2sql.backends.base import BackendError, GenerationRequest

SYSTEM_PROMPT = """You translate business questions into one SQLite SELECT query.

Rules:
- Output exactly one SQL statement and nothing else: no explanation, no markdown.
- Use only the tables and columns listed in the schema. Never invent names.
- Only SELECT is allowed. Never write INSERT, UPDATE, DELETE, DROP, PRAGMA or ATTACH.
- Columns marked PII can be selected but never used in WHERE, JOIN, GROUP BY or ORDER BY.
- Use the BUSINESS DEFINITIONS exactly when a question uses one of those terms.
- Dates are ISO text (YYYY-MM-DD); use strftime('%Y', col) for years and
  strftime('%Y-%m', col) for months.
- Add ORDER BY with LIMIT for 'top N' questions. Do not add a LIMIT otherwise.
- If the question asks for something outside the schema, return: SELECT 'unanswerable'"""

FEW_SHOT = """Example (different database):
Question: How many users signed up in 2021?
SQL: SELECT COUNT(*) FROM users WHERE strftime('%Y', signup_date) = '2021'"""


def build_prompt(request: GenerationRequest) -> str:
    parts = [f"SCHEMA\n{request.schema.render()}", FEW_SHOT, f"Question: {request.question}"]
    for attempt in request.history:
        parts.append(
            f"Your previous SQL was rejected.\nSQL: {attempt.sql}\nProblem: {attempt.reason}\n"
            "Write a corrected single SELECT statement."
        )
    parts.append("SQL:")
    return "\n\n".join(parts)


_FENCE = re.compile(r"```(?:sql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_sql(text: str) -> str | None:
    """Pull the SQL out of a model reply (handles code fences and a leading 'SQL:' label)."""
    if not text:
        return None
    fenced = _FENCE.search(text)
    body = fenced.group(1) if fenced else text
    body = re.sub(r"^\s*(sql|query)\s*:\s*", "", body.strip(), flags=re.IGNORECASE)
    match = re.search(r"\b(with|select)\b", body, flags=re.IGNORECASE)
    if match is None:
        return body.strip() or None  # let the guard see (and reject) whatever it is
    body = body[match.start() :]
    return body.strip().rstrip("`").strip() or None


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> Any:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise BackendError(f"{type(exc).__name__}: {exc}") from exc


class OllamaBackend:
    """Local models served by Ollama (``ollama serve``)."""

    def __init__(
        self,
        model: str = "llama3.2",
        base_url: str | None = None,
        timeout: float = 900.0,
        seed: int = 7,
    ) -> None:
        self.model = model
        self.base_url = (
            base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
        ).rstrip("/")
        if not self.base_url.startswith("http"):
            self.base_url = f"http://{self.base_url}"
        self.timeout = timeout
        self.seed = seed
        self.name = f"ollama:{model}"

    def generate(self, request: GenerationRequest) -> str | None:
        payload = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": 0, "seed": self.seed, "num_predict": 300},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_prompt(request)},
            ],
        }
        reply = _post_json(f"{self.base_url}/api/chat", payload, {}, self.timeout)
        return extract_sql(reply.get("message", {}).get("content", ""))


class OpenAICompatBackend:
    """Any server that speaks ``POST {base_url}/chat/completions`` (OpenAI, vLLM, LM Studio)."""

    def __init__(
        self,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")
        self.timeout = timeout
        self.name = f"openai-compatible:{model}"

    def generate(self, request: GenerationRequest) -> str | None:
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_prompt(request)},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        reply = _post_json(f"{self.base_url}/chat/completions", payload, headers, self.timeout)
        return extract_sql(reply["choices"][0]["message"]["content"])
