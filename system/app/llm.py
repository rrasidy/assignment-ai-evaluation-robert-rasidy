"""
Akses ke Gemini API: satu client bersama, semua panggilan async, dengan timeout dan
retry singkat untuk gangguan sementara (429/5xx). Setiap panggilan mencatat token.
"""

import os
import time

from google import genai
from google.genai import types

from app.config import CHAT_MODEL, EMBED_MODEL, MAX_OUTPUT_TOKENS, REQUEST_TIMEOUT_MS
from app.observability import logger, traceable


_client = genai.Client(
    api_key=os.environ.get("GEMINI_API_KEY"),
    http_options=types.HttpOptions(
        timeout=REQUEST_TIMEOUT_MS,
        retry_options=types.HttpRetryOptions(
            attempts=2, initial_delay=1.0, max_delay=4.0, http_status_codes=[429, 500, 502, 503, 504]
        ),
    ),
)


@traceable(run_type="embedding", name="gemini_embed")
async def embed(texts: list[str], task_type: str) -> list[list[float]]:
    """Embedding beberapa teks dalam SATU panggilan API (batch)."""
    result = await _client.aio.models.embed_content(
        model=EMBED_MODEL,
        contents=texts,
        config=types.EmbedContentConfig(task_type=task_type),
    )
    return [e.values for e in result.embeddings]


@traceable(run_type="llm", name="gemini_generate")
async def generate(
    prompt: str,
    system_instruction: str | None = None,
    temperature: float = 0.0,
    max_output_tokens: int = MAX_OUTPUT_TOKENS,
) -> str:
    start = time.perf_counter()
    response = await _client.aio.models.generate_content(
        model=CHAT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        ),
    )
    usage = response.usage_metadata
    logger.info(
        "llm_call model=%s latency_ms=%.0f prompt_tokens=%s output_tokens=%s",
        CHAT_MODEL,
        (time.perf_counter() - start) * 1000,
        getattr(usage, "prompt_token_count", None),
        getattr(usage, "candidates_token_count", None),
    )
    return (response.text or "").strip()
