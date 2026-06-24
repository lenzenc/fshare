"""Step 2 of the pipeline: extract structured fields from a classified document."""
from __future__ import annotations

import time

from .llm import LLMInteraction, extract_raw_text, get_client, get_model, make_content_block
from .schemas import DocType, EXTRACTION_SCHEMA_MAP

_EXTRACT_PROMPT_TEMPLATE = """\
You are an expert financial data extractor working on behalf of a financial advisor.

This document has been classified as: {doc_description}.

Extract every available data field from the document. For each field:
  • Set the value to the exact figure shown in the document.
  • Set to null if the field is absent or unreadable.
  • Add the field name to low_confidence_fields if you are uncertain about the value.
  • Set extraction_confidence to your overall confidence (0.0–1.0) in the extraction.

Rules:
  • Be precise: copy numeric amounts exactly, do not round or estimate.
  • For SSNs / account numbers: capture ONLY the last 4 digits if shown (e.g. "7842").
  • Do NOT hallucinate values — only extract what is explicitly shown."""


def _build_extract_prompt(schema_cls: type) -> str:
    """Build a doc-type-aware extract prompt from the schema's docstring.

    Each extraction model in schemas.py has a docstring of the form
    "Extracted fields from <description>." — we strip the boilerplate prefix
    and trailing period to get a clean description, e.g.
    "IRS Form W-2 (Wage and Tax Statement)".
    """
    raw_doc = (schema_cls.__doc__ or "").strip()
    prefix = "Extracted fields from "
    if raw_doc.startswith(prefix):
        description = raw_doc[len(prefix):].rstrip(".")
    else:
        description = raw_doc or schema_cls.__name__
    return _EXTRACT_PROMPT_TEMPLATE.format(doc_description=description)


async def extract(
    doc_type: DocType,
    file_bytes: bytes,
    media_type: str,
) -> tuple[object, LLMInteraction]:
    """Extract structured data. Returns (result, interaction) for activity logging."""
    client = get_client()
    model = get_model()
    schema_cls = EXTRACTION_SCHEMA_MAP[doc_type]
    block = make_content_block(file_bytes, media_type)
    schema = schema_cls.model_json_schema()
    prompt = _build_extract_prompt(schema_cls)

    t0 = time.perf_counter()
    response = await client.messages.parse(
        model=model,
        max_tokens=2048,
        messages=[
            {
                "role": "user",
                "content": [
                    block,
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        output_format=schema_cls,
    )
    latency_ms = (time.perf_counter() - t0) * 1000

    interaction = LLMInteraction(
        step="extract",
        model=response.model,
        prompt=prompt,
        json_schema=schema,
        raw_output=extract_raw_text(response),
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        latency_ms=round(latency_ms, 1),
    )
    return response.parsed_output, interaction
