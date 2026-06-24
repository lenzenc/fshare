"""FastAPI application entry point.

Endpoints:
  GET  /                               — Home hub (navigation landing page)
  GET  /upload                         — Upload tool UI
  GET  /records                        — Records viewer UI
  GET  /data-model                     — Data-model reference page
  GET  /activity                       — LLM Activity page
  GET  /schema                         — Live JSON schema (introspected from Pydantic models)
  POST /upload                         — Classify + extract a document; discard raw bytes
  GET  /record/{client_id}             — Unified client profile (structured data only)
  GET  /record/{client_id}/docs        — Per-document extraction history
  GET  /record/{client_id}/file/{doc_type} — Serve retained document bytes (demo mode)
  GET  /activity/{client_id}           — LLM call log for a client
  POST /admin/clear                    — Delete all persisted records and activity (demo reset)
"""
from __future__ import annotations

import os
import types
import typing
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # must happen before anthropic client is created

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .classify import classify
from .extract import extract
from .schemas import EXTRACTION_SCHEMA_MAP
from .store import (
    DOC_SECTIONS, SECTION_INFO,
    clear_all, get_doc_file, get_unified, init_db,
    list_activity, list_doc_records,
    log_activity, save_doc_file, upsert_record,
)

# Set to False (or env FSHARE_RETAIN_FILES=0) to restore the production zero-storage posture.
# When True, raw document bytes are persisted to the doc_files table so they can be previewed
# in Records history — clearly a demo-only behavior.
RETAIN_FILES: bool = os.environ.get("FSHARE_RETAIN_FILES", "1") != "0"

_STATIC = Path(__file__).parent / "static"

ALLOWED_MEDIA_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="fshare — AI Document Extraction POC",
    description="Upload a financial document; Claude classifies it and extracts every field as structured data — no manual data entry required.",
    version="0.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=_STATIC), name="static")


@app.get("/", include_in_schema=False)
async def home_page() -> FileResponse:
    return FileResponse(_STATIC / "home.html")


@app.get("/upload", include_in_schema=False)
async def upload_page() -> FileResponse:
    return FileResponse(_STATIC / "index.html")


@app.get("/records", include_in_schema=False)
async def records_page() -> FileResponse:
    return FileResponse(_STATIC / "records.html")


@app.get("/data-model", include_in_schema=False)
async def data_model_page() -> FileResponse:
    return FileResponse(_STATIC / "data-model.html")


@app.get("/activity", include_in_schema=False)
async def activity_page() -> FileResponse:
    return FileResponse(_STATIC / "activity.html")


# ---------------------------------------------------------------------------
# /schema — live introspection of Pydantic models + section metadata
# ---------------------------------------------------------------------------

_DOC_TYPE_META: dict[str, dict] = {
    "w2": {
        "label": "W-2",
        "description": "IRS Form W-2 — employer-reported wages and tax withholdings for the calendar year.",
    },
    "form_1040": {
        "label": "Form 1040",
        "description": "IRS Form 1040 — the client's filed US Individual Income Tax Return.",
    },
    "brokerage_statement": {
        "label": "Brokerage Statement",
        "description": "Taxable brokerage account statement showing portfolio holdings and total value.",
    },
    "retirement_statement": {
        "label": "401k / IRA Statement",
        "description": "Tax-advantaged retirement account statement (401k, 403b, IRA, Roth IRA, or SEP-IRA).",
    },
    "pay_stub": {
        "label": "Pay Stub",
        "description": "Employer pay stub showing gross earnings, pre-tax deductions, tax withholdings, net pay, and YTD totals.",
    },
    "form_1099": {
        "label": "Form 1099",
        "description": "IRS Form 1099 reporting passive income — interest (INT), dividends (DIV), or retirement distributions (R).",
    },
}

_META_FIELDS = {"extraction_confidence", "low_confidence_fields"}


def _friendly_type(ann) -> str:
    """Render a Python type annotation as a human-readable string."""
    origin = typing.get_origin(ann)
    args = typing.get_args(ann)

    # typing.Union (covers Optional[X] = Union[X, None])
    if origin is typing.Union:
        non_none = [a for a in args if a is not type(None)]
        return _friendly_type(non_none[0]) if len(non_none) == 1 else " | ".join(_friendly_type(a) for a in non_none)

    # Python 3.10+ X | Y union syntax
    union_type = getattr(types, "UnionType", None)
    if union_type and isinstance(ann, union_type):
        non_none = [a for a in args if a is not type(None)]
        return _friendly_type(non_none[0]) if len(non_none) == 1 else " | ".join(_friendly_type(a) for a in non_none)

    # list[X]
    if origin is list:
        if args:
            inner = args[0]
            if isinstance(inner, type) and issubclass(inner, BaseModel):
                sub = ", ".join(inner.model_fields.keys())
                return f"list of {inner.__name__} ({sub})"
            return f"list of {_friendly_type(inner)}"
        return "list"

    # dict[K, V]
    if origin is dict:
        return "map (label → amount)"

    if ann is str:   return "text"
    if ann is float: return "number"
    if ann is int:   return "integer"
    if ann is bool:  return "boolean"
    return getattr(ann, "__name__", str(ann))


def _sub_fields(ann) -> list[dict] | None:
    """If annotation is list[BaseModel], return the sub-model's fields."""
    origin = typing.get_origin(ann)
    args = typing.get_args(ann)

    # Unwrap Optional first
    if origin is typing.Union:
        non_none = [a for a in args if a is not type(None)]
        if non_none:
            return _sub_fields(non_none[0])

    if origin is list and args:
        inner = args[0]
        if isinstance(inner, type) and issubclass(inner, BaseModel):
            return [
                {
                    "name": fname,
                    "type": _friendly_type(fi.annotation),
                    "description": fi.description or "",
                    "required": fi.is_required(),
                }
                for fname, fi in inner.model_fields.items()
            ]
    return None


@app.get("/schema")
async def get_schema() -> JSONResponse:
    """Return a live JSON description of the unified-record data model."""
    # Build sections map: income/tax/assets → {label, icon, description, doc_types:[...]}
    sections: dict[str, dict] = {}
    for section_key, info in SECTION_INFO.items():
        doc_types_in_section = [dt for dt, sects in DOC_SECTIONS.items() if section_key in sects]
        sections[section_key] = {**info, "doc_types": doc_types_in_section}

    # Build doc_types map
    doc_types: dict[str, dict] = {}
    for doc_type_enum, model_cls in EXTRACTION_SCHEMA_MAP.items():
        key = doc_type_enum.value
        meta = _DOC_TYPE_META.get(key, {"label": key, "description": ""})
        fields = []
        for fname, fi in model_cls.model_fields.items():
            sub = _sub_fields(fi.annotation)
            field_entry: dict = {
                "name": fname,
                "type": _friendly_type(fi.annotation),
                "description": fi.description or "",
                "required": fi.is_required(),
                "is_meta": fname in _META_FIELDS,
            }
            if sub is not None:
                field_entry["sub_fields"] = sub
            fields.append(field_entry)

        doc_types[key] = {
            "label":       meta["label"],
            "description": meta["description"],
            "sections":    DOC_SECTIONS.get(key, []),
            "fields":      fields,
        }

    return JSONResponse({"sections": sections, "doc_types": doc_types})


@app.post("/upload")
async def upload_document(
    file: UploadFile = File(..., description="PDF or image of a financial document"),
    client_id: str = Form(default="demo-client-001", description="Advisor's client identifier"),
) -> JSONResponse:
    """
    Pipeline:
    1. Classify the uploaded document (Claude structured output).
    2. Extract advisor-relevant fields (Claude structured output, type-specific schema).
    3. Discard raw bytes — they never touch disk.
    4. Persist only the structured record to SQLite.
    """
    media_type = file.content_type or ""
    if media_type not in ALLOWED_MEDIA_TYPES:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{media_type}'. Upload a PDF or JPEG/PNG image.",
        )

    # Hold bytes in memory only for the duration of this request
    file_bytes = await file.read()

    # Note for the activity log — describes the document without storing it
    document_note = (
        f"📎 {file.filename or 'document'} ({media_type}) — "
        "file bytes held in memory only and discarded after this request"
    )

    # --- Step 1: Classify ---
    classification, classify_interaction = await classify(file_bytes, media_type)

    # --- Step 2: Extract ---
    extracted, extract_interaction = await extract(classification.doc_type, file_bytes, media_type)

    # --- Step 3: Optionally retain bytes for demo preview, then discard from request scope ---
    if RETAIN_FILES:
        save_doc_file(client_id, classification.doc_type.value, file.filename, media_type, file_bytes)
    del file_bytes  # bytes never linger in the request scope regardless of retention mode

    # --- Step 4: Persist structured record ---
    data_dict = extracted.model_dump()
    upsert_record(client_id, classification.doc_type.value, data_dict, file.filename)

    # --- Step 5: Log LLM activity (prompt + output only; no file bytes) ---
    log_activity(client_id, classification.doc_type.value, file.filename, classify_interaction, document_note)
    log_activity(client_id, classification.doc_type.value, file.filename, extract_interaction, document_note)

    compliance_note = (
        "Demo mode: original file retained in doc_files table for preview. "
        "Set FSHARE_RETAIN_FILES=0 to restore the production zero-storage posture."
        if RETAIN_FILES else
        "Raw file was held in memory only and has been discarded. "
        "Only the structured record above was persisted to the database."
    )
    return JSONResponse({
        "client_id": client_id,
        "filename": file.filename,
        "doc_type": classification.doc_type.value,
        "classification_confidence": round(classification.confidence, 3),
        "extraction_confidence": data_dict.get("extraction_confidence"),
        "low_confidence_fields": data_dict.get("low_confidence_fields", []),
        "extracted": data_dict,
        "retained": RETAIN_FILES,
        "compliance_note": compliance_note,
    })


@app.get("/record/{client_id}")
async def get_client_record(client_id: str) -> JSONResponse:
    """Return the unified structured profile for a client (all document types merged)."""
    record = get_unified(client_id)
    if not record:
        raise HTTPException(
            status_code=404,
            detail=f"No record found for client '{client_id}'.",
        )
    return JSONResponse(record)


@app.get("/record/{client_id}/docs")
async def get_client_docs(client_id: str) -> JSONResponse:
    """Return per-document extraction history for a client, most recent first."""
    return JSONResponse(list_doc_records(client_id))


@app.get("/record/{client_id}/file/{doc_type}")
async def get_client_doc_file(client_id: str, doc_type: str) -> Response:
    """Return retained document bytes for demo preview (requires FSHARE_RETAIN_FILES=1)."""
    f = get_doc_file(client_id, doc_type)
    if not f:
        raise HTTPException(
            status_code=404,
            detail=f"No retained file for client '{client_id}' / doc_type '{doc_type}'.",
        )
    disposition = f"inline; filename=\"{f['filename'] or doc_type}\""
    return Response(
        content=f["content"],
        media_type=f["media_type"],
        headers={"Content-Disposition": disposition},
    )


@app.get("/activity/{client_id}")
async def get_client_activity(client_id: str) -> JSONResponse:
    """Return LLM call log (prompt + output) for a client, most recent first."""
    return JSONResponse(list_activity(client_id))


@app.post("/admin/clear")
async def admin_clear_db() -> JSONResponse:
    """Delete all persisted records and LLM activity. Used for demo resets."""
    counts = clear_all()
    return JSONResponse(counts)
