"""
dyslexia_engine/model/client.py
call_model(): the one place that talks to a model. Mock or real, chosen by config only.

Real mode sends a standard POST {MODEL_BASE_URL}/chat/completions (OpenAI format), so the same
code works with Ollama locally or RunPod later. It returns the assistant's reply as a string;
parsing and validating that string is the caller's job (see the runner).
"""
import logging
import os

import httpx

from .config import ModelConfig
from .mock import mock_response

log = logging.getLogger("app.model")

# Output-token limits per task. Without a limit, OpenRouter reserves the model's maximum output
# against your balance and answers 402 when it can't cover that.
_TASK_MAX_TOKENS = {
    "level2_text_recs": 4000,
    "level3_flowchart_recs": 4000,
    "genui": 6000,
}
_DEFAULT_MAX_TOKENS = 4000


def _max_tokens_for(task: str) -> int:
    """MODEL_MAX_TOKENS (if set) applies to every task; otherwise the per-task value is used."""
    override = os.environ.get("MODEL_MAX_TOKENS")
    if override:
        try:
            return int(override)
        except ValueError:
            log.warning("MODEL_MAX_TOKENS=%r is not an integer; using the per-task default", override)
    return _TASK_MAX_TOKENS.get(task, _DEFAULT_MAX_TOKENS)


class ModelCallError(Exception):
    """The model could not be reached or returned an unusable HTTP response."""


def call_model(
    messages: list[dict],
    *,
    task: str,
    config: ModelConfig | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Send chat `messages` and return the reply text.

    task:      "level2_text_recs" | "level3_flowchart_recs" | "genui" ... used by the mock to pick
               its fixed reply, and in real mode to pick the output-token limit.
    config:    defaults to ModelConfig.from_env().
    transport: for tests, to fake the HTTP layer without a network.
    """
    config = config or ModelConfig.from_env()
    if config.mock:
        return mock_response(task)

    config.require_real()
    headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
    payload = {
        "model": config.model_name,
        "messages": messages,
        "max_tokens": _max_tokens_for(task),
    }
    if config.temperature is not None:
        payload["temperature"] = config.temperature
    if config.reasoning_effort:
        payload["reasoning_effort"] = config.reasoning_effort
    try:
        with httpx.Client(timeout=config.timeout, transport=transport) as http:
            response = http.post(f"{config.base_url}/chat/completions", json=payload, headers=headers)
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
    except httpx.HTTPStatusError as e:
        body = e.response.text[:500]
        log.warning("task=%s provider_error status=%s body=%s", task, e.response.status_code, body)
        raise ModelCallError(f"Model server returned HTTP {e.response.status_code}: {body}") from None
    except httpx.ReadTimeout:  # connected, but no reply in time: a slow model (a connect timeout still means "unreachable")
        raise ModelCallError(
            f"The model did not answer within {config.timeout:g} seconds. "
            "Raise MODEL_TIMEOUT, or use a faster or smaller model."
        ) from None
    except httpx.HTTPError as e:
        raise ModelCallError(f"Could not reach the model at {config.base_url}: {type(e).__name__}.") from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise ModelCallError("The model server's reply was not in OpenAI chat-completions format.") from None