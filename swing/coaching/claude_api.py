"""Calling Claude for a deep analysis (the in-app path)."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from swing.coaching.bundle import SwingBundle
from swing.coaching.prompt import user_text
from swing.storage.repositories import Usage

MODEL = "claude-opus-5-5"
# Server-side fallback: if a safety classifier declines, the API retries on
# the model Anthropic recommends for that category instead of failing.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 32000
# Opus 5.5 list prices, USD per million tokens (cache writes are 1.25x input).
PRICE_INPUT, PRICE_OUTPUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 4.0, 20.0, 0.20, 5.0
ESTIMATE = "about 10–25¢"


class ClaudeUnavailable(Exception):
    """No usable credentials. The message tells the user how to set them up."""


class ClaudeFailed(Exception):
    """The call ran but didn't produce an analysis. The message is user-facing."""


@dataclass(frozen=True)
class ClaudeReply:
    text: str
    model: str
    usage: Usage


class ClaudeTransport(Protocol):
    def complete(self, system: str, content: list[dict[str, Any]], schema: dict[str, Any]) -> ClaudeReply:
        """Send one request; return the JSON text Claude wrote.

        Raises ClaudeUnavailable or ClaudeFailed.
        """
        ...


NO_CREDENTIALS = (
    "Deep analysis needs an Anthropic API key. Either run `ant auth login`, or set ANTHROPIC_API_KEY "
    "in the terminal you start the app from, then restart the app. Exporting for Claude Code works without one."
)


def credentials_available() -> bool:
    """Best-effort check that the SDK will find credentials (env vars or an `ant auth login` profile)."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    profiles = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "anthropic"
    return profiles.is_dir() and any(profiles.iterdir())


def request_content(bundle: SwingBundle) -> list[dict[str, Any]]:
    """The user message: the swing's facts, then each key frame with its label."""
    labels = {p.key: p.label for p in bundle.module.phases()}
    content: list[dict[str, Any]] = [{"type": "text", "text": user_text(bundle.facts)}]
    for frame in bundle.key_frames:
        content.append({"type": "text", "text": f"Key frame {frame.phase} · {labels.get(frame.phase, '')}"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.standard_b64encode(frame.jpeg).decode("ascii"),
        }})
    content.append({"type": "text", "text": "Write the analysis now, as JSON matching the schema."})
    return content


class AnthropicTransport:
    """ClaudeTransport over the official SDK: streaming, structured output, cached instructions."""

    def complete(self, system: str, content: list[dict[str, Any]], schema: dict[str, Any]) -> ClaudeReply:
        import anthropic  # only needed for the in-app path

        try:
            client = anthropic.Anthropic()
            # Streaming: a long, high-effort answer can't time out mid-request.
            with client.beta.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                # The instructions are identical for every swing, so cache them.
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}],
                output_config={"effort": "high", "format": {"type": "json_schema", "schema": schema}},
            ) as stream:
                message = stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise ClaudeUnavailable("The Anthropic API rejected the credentials. " + NO_CREDENTIALS) from exc
        except anthropic.PermissionDeniedError as exc:
            raise ClaudeUnavailable("This API key can't use the model. " + NO_CREDENTIALS) from exc
        except anthropic.RateLimitError as exc:
            raise ClaudeFailed("Rate limited by the Anthropic API. Try again in a minute.") from exc
        except anthropic.BadRequestError as exc:
            raise ClaudeFailed(f"The request was rejected: {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise ClaudeFailed(f"Anthropic API error {exc.status_code}. Try again later.") from exc
        except anthropic.APIConnectionError as exc:
            raise ClaudeFailed("Couldn't reach the Anthropic API. Check the internet connection.") from exc
        except anthropic.AnthropicError as exc:  # e.g. no credentials could be resolved
            raise ClaudeUnavailable(NO_CREDENTIALS) from exc

        if message.stop_reason == "refusal":
            raise ClaudeFailed("Claude declined to analyze this swing.")
        if message.stop_reason == "max_tokens":
            raise ClaudeFailed("The analysis was cut off before it finished. Try again.")
        text = next((block.text for block in message.content if block.type == "text"), None)
        if not text:
            raise ClaudeFailed("Claude returned no analysis.")
        return ClaudeReply(text, message.model, _usage(message.usage))


def _usage(usage: Any) -> Usage:
    fresh = usage.input_tokens or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    output = usage.output_tokens or 0
    cost = (fresh * PRICE_INPUT + cache_read * PRICE_CACHE_READ + cache_write * PRICE_CACHE_WRITE
            + output * PRICE_OUTPUT) / 1_000_000
    return Usage(fresh + cache_read + cache_write, output, round(cost, 4))
