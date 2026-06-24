"""Step 1 of the pipeline: classify an uploaded document into one of the six types."""
from __future__ import annotations

import time

from .llm import LLMInteraction, extract_raw_text, get_client, get_model, make_content_block
from .schemas import ClassificationResult

_CLASSIFY_PROMPT = """\
You are an expert financial document classifier working for a wealth-management firm.

Examine the document and classify it as EXACTLY ONE of these types:
  form_1040            — IRS Form 1040 US Individual Income Tax Return
  w2                   — IRS Form W-2 Wage and Tax Statement
  brokerage_statement  — Brokerage or taxable investment account statement
  retirement_statement — 401(k), 403(b), IRA, Roth IRA, or SEP-IRA account statement
  pay_stub             — Pay stub / earnings statement from an employer
  form_1099            — IRS Form 1099 (INT, DIV, or R variant)

Return:
  doc_type   — one of the enum values above (exact string)
  confidence — your confidence 0.0–1.0 that this classification is correct

If the document does not clearly match any type, choose the closest match with a low \
confidence score rather than refusing."""


async def classify(
    file_bytes: bytes,
    media_type: str,
) -> tuple[ClassificationResult, LLMInteraction]:
    """Classify uploaded bytes. Returns (result, interaction) for activity logging."""
    client = get_client()
    model = get_model()
    block = make_content_block(file_bytes, media_type)
    schema = ClassificationResult.model_json_schema()

    t0 = time.perf_counter()
    response = await client.messages.parse(
        model=model,
        max_tokens=256,
        messages=[
            {
                "role": "user",
                "content": [
                    block,
                    {"type": "text", "text": _CLASSIFY_PROMPT},
                ],
            }
        ],
        output_format=ClassificationResult,
    )
    latency_ms = (time.perf_counter() - t0) * 1000

    interaction = LLMInteraction(
        step="classify",
        model=response.model,
        prompt=_CLASSIFY_PROMPT,
        json_schema=schema,
        raw_output=extract_raw_text(response),
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        latency_ms=round(latency_ms, 1),
    )
    return response.parsed_output, interaction
