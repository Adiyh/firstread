"""One small client for OpenRouter. Agents ask for a structured answer and get text plus usage."""
import time

import httpx

from app.config import settings

RETRY = {429, 502, 503}
MESSAGES = {
    401: "OpenRouter rejected the API key.",
    402: "The OpenRouter account or key is out of credit.",
    403: "OpenRouter blocked the request. Check the key's limits and privacy settings.",
    404: "OpenRouter has no provider for this model with the settings we need.",
    429: "The model is busy. Try again shortly.",
    503: "OpenRouter has no provider available for this model right now.",
}


class LLMError(Exception):
    """Safe to show to the user."""


def make_http() -> httpx.Client:
    if not settings.openrouter_api_key:
        raise LLMError("No OpenRouter API key is set.")
    return httpx.Client(
        base_url="https://openrouter.ai/api/v1",
        headers={"Authorization": f"Bearer {settings.openrouter_api_key}", "X-OpenRouter-Title": "FirstRead"},
        timeout=180,
    )


def _fail(code):
    raise LLMError(MESSAGES.get(code, f"The model returned an error ({code}). Try again."))


def ask(http: httpx.Client, messages: list[dict], name: str, schema: dict, model: str | None = None) -> dict:
    body = {
        "model": model or settings.openrouter_model,
        "messages": messages,
        "max_tokens": 16000,
        "reasoning": {"effort": "low"},
        "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
        # Only providers that honour the schema and do not collect the data.
        "provider": {"require_parameters": True, "data_collection": "deny"},
        "plugins": [{"id": "file-parser", "pdf": {"engine": "native"}}],
    }
    for last_try in (False, True):
        try:
            response = http.post("/chat/completions", json=body)
        except httpx.TimeoutException as exc:
            raise LLMError("The model took too long to answer. Try again.") from exc
        except httpx.HTTPError as exc:
            raise LLMError("Could not reach OpenRouter. Try again shortly.") from exc
        if response.status_code not in RETRY or last_try:
            break
        time.sleep(2)
    if response.status_code != 200:
        _fail(response.status_code)
    try:
        data = response.json()
    except ValueError as exc:
        raise LLMError("OpenRouter sent an unreadable answer. Try again.") from exc
    # OpenRouter can report a provider's failure inside a 200.
    if data.get("error") or not data.get("choices"):
        _fail((data.get("error") or {}).get("code", "no answer"))
    choice = data["choices"][0]
    if choice.get("error"):
        _fail(choice["error"].get("code", "unknown"))
    if choice.get("finish_reason") != "stop":
        raise LLMError(f"The agent did not finish ({choice.get('finish_reason')}). Try again.")
    usage = data.get("usage") or {}
    return {
        "text": choice["message"].get("content") or "",
        "model": data.get("model") or body["model"],
        "generation": data.get("id"),
        "input_tokens": usage.get("prompt_tokens", 0),
        "output_tokens": usage.get("completion_tokens", 0),
        "cost_usd": usage.get("cost") or 0,
    }
