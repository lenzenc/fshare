"""Anthropic client initialisation, content-block helpers, and interaction capture."""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass

from anthropic import AsyncAnthropic

_client: AsyncAnthropic | None = None


def get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic()  # reads ANTHROPIC_API_KEY from env
    return _client


def get_model() -> str:
    return os.environ.get("FSHARE_MODEL", "claude-opus-4-8")


def make_content_block(file_bytes: bytes, media_type: str) -> dict:
    """Build a Claude content block (document or image) from raw bytes.

    PDFs → ``document`` block with base64 source.
    Images → ``image`` block with base64 source.
    Claude handles both natively; no external OCR needed.
    """
    b64 = base64.standard_b64encode(file_bytes).decode("utf-8")
    if media_type == "application/pdf":
        return {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": b64,
            },
        }
    # image/* (jpeg, png, webp, gif)
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": b64,
        },
    }


# ---------------------------------------------------------------------------
# LLM interaction capture (prompt + output + metadata; no document bytes)
# ---------------------------------------------------------------------------

@dataclass
class LLMInteraction:
    """Captures one Claude API call for logging — never includes document bytes."""
    step: str            # "classify" or "extract"
    model: str           # actual model ID returned by the API
    prompt: str          # the text prompt sent
    json_schema: dict    # the output format schema enforced
    raw_output: str      # raw text content Claude returned
    input_tokens: int
    output_tokens: int
    latency_ms: float    # wall-clock time for the API call


def extract_raw_text(response) -> str:
    """Concatenate all text blocks from a ParsedMessage response."""
    parts = [block.text for block in response.content if block.type == "text" and block.text]
    return "\n".join(parts)
