"""The only place that talks to a language model. Any service with OpenAI's chat API will do."""

import json
import logging
import math

import httpx

from app.config import get_settings
from app.errors import AppError

log = logging.getLogger("codeintel.ai")
MAX_ANSWER_TOKENS = 2500  # includes the model's own reasoning


def is_enabled() -> bool:
    return bool(get_settings().groq_api_key.get_secret_value())


def ai_client() -> httpx.Client:
    settings = get_settings()
    return httpx.Client(
        base_url=settings.ai_base_url,
        headers={"Authorization": f"Bearer {settings.groq_api_key.get_secret_value()}"},
        timeout=httpx.Timeout(60, connect=10),
    )


def _wait(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    minutes = math.ceil(seconds / 60)
    return f"{minutes} minutes" if minutes < 90 else f"{math.ceil(minutes / 60)} hours"


def complete(client: httpx.Client, messages: list[dict], schema: dict) -> tuple[dict, int]:
    """The answer in the shape of `schema`, and the tokens it took."""
    if not is_enabled():
        raise AppError(503, "ai_not_configured", "No AI key is set. Add GROQ_API_KEY to .env.")
    settings = get_settings()
    body = {
        "model": settings.ai_model,
        "messages": messages,
        "temperature": 0.2,
        "reasoning_effort": "low",
        "include_reasoning": False,
        "max_completion_tokens": MAX_ANSWER_TOKENS,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "strict": True, "schema": schema},
        },
    }
    try:
        response = client.post("chat/completions", json=body)
    except httpx.HTTPError as error:
        # The exception is not logged whole: it can hold the request with its code and key.
        log.warning("AI request failed: %s", type(error).__name__)
        raise AppError(502, "ai_unreachable", "The AI service could not be reached.") from None

    status = response.status_code
    if status == 429:
        try:
            seconds = max(1, math.ceil(float(response.headers.get("retry-after", ""))))
        except ValueError:
            seconds = 60
        message = f"The AI service's free limit is used up for now. Try again in {_wait(seconds)}."
        raise AppError(429, "ai_rate_limited", message, retry_after=seconds)
    if status in (401, 403):
        raise AppError(502, "ai_key_rejected", "The AI service did not accept GROQ_API_KEY.")
    if status != 200:
        # Only the short code: the message can quote the code that was sent.
        try:
            code = str(response.json()["error"]["code"])[:60]
        except ValueError, KeyError, TypeError:
            code = "no code"
        log.warning("AI service answered %s (%s)", status, code)
        if status == 413:
            raise AppError(502, "ai_too_large", "This was too much code for one AI request.")
        raise AppError(502, "ai_failed", f"The AI service failed (status {status}). Try again.")
    try:
        data = response.json()
        choice = data["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError("cut off")
        return json.loads(choice["message"]["content"]), data["usage"]["total_tokens"]
    except ValueError, KeyError, IndexError, TypeError:
        raise AppError(502, "ai_bad_answer", "The AI's answer was incomplete. Try again.") from None
