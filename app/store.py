"""SQLite persistence layer.

Only structured, extracted data is stored — raw file bytes are never written here.
The unified record accumulates fields across multiple document uploads for the same client.
The llm_activity table stores prompt + output text (never document bytes) for audit/demo.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .llm import LLMInteraction

DB_PATH = Path("fshare.db")

_DDL = """
CREATE TABLE IF NOT EXISTS doc_records (
    client_id    TEXT NOT NULL,
    doc_type     TEXT NOT NULL,
    extracted    TEXT NOT NULL,   -- JSON blob of extracted fields
    filename     TEXT,            -- original uploaded filename (may be NULL for older rows)
    uploaded_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (client_id, doc_type)
);

CREATE TABLE IF NOT EXISTS unified_records (
    client_id   TEXT PRIMARY KEY,
    income      TEXT,   -- JSON: w2 + pay_stub + form_1040
    tax         TEXT,   -- JSON: form_1040 + form_1099
    assets      TEXT,   -- JSON: brokerage_statement + retirement_statement
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS llm_activity (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id     TEXT    NOT NULL,
    doc_type      TEXT,
    filename      TEXT,
    step          TEXT    NOT NULL,   -- "classify" or "extract"
    model         TEXT    NOT NULL,
    prompt        TEXT    NOT NULL,
    document_note TEXT,              -- e.g. "📎 w2.pdf (application/pdf) — file bytes not stored"
    json_schema   TEXT    NOT NULL,  -- JSON: the enforced output schema
    raw_output    TEXT    NOT NULL,  -- raw text returned by Claude
    input_tokens  INTEGER,
    output_tokens INTEGER,
    latency_ms    REAL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS doc_files (
    client_id   TEXT NOT NULL,
    doc_type    TEXT NOT NULL,
    filename    TEXT,
    media_type  TEXT NOT NULL,
    content     BLOB NOT NULL,   -- raw document bytes (demo-only retention)
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (client_id, doc_type)
);
"""

# Which section each doc_type contributes to (also exported for /schema endpoint)
DOC_SECTIONS: dict[str, list[str]] = {
    "w2":                   ["income"],
    "pay_stub":             ["income"],
    "form_1040":            ["income", "tax"],
    "form_1099":            ["tax"],
    "brokerage_statement":  ["assets"],
    "retirement_statement": ["assets"],
}

# Human-readable metadata for each unified-record section
SECTION_INFO: dict[str, dict] = {
    "income": {
        "label":       "Income",
        "icon":        "💰",
        "description": (
            "Earned and reported income attributes drawn from wages, tax returns, "
            "and pay records. Gives the advisor a complete picture of the client's "
            "income stability, composition, and effective tax rate."
        ),
    },
    "tax": {
        "label":       "Tax",
        "icon":        "🧾",
        "description": (
            "Tax liability, payments, refunds, and passive investment income "
            "attributes. Drawn from filed returns and 1099s so the advisor "
            "understands the client's total tax position and obligations."
        ),
    },
    "assets": {
        "label":       "Assets",
        "icon":        "📈",
        "description": (
            "Investable asset balances, portfolio holdings, and retirement account "
            "details. Forms the foundation of the advisor's net-worth analysis, "
            "allocation review, and retirement-readiness assessment."
        ),
    },
}


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(_DDL)
        # Idempotent migration: add filename column if the DB predates this change
        existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(doc_records)")}
        if "filename" not in existing_cols:
            conn.execute("ALTER TABLE doc_records ADD COLUMN filename TEXT")
        conn.commit()


def upsert_record(client_id: str, doc_type: str, data: dict, filename: str | None = None) -> None:
    """Persist extracted fields and merge into the unified client profile."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """INSERT OR REPLACE INTO doc_records (client_id, doc_type, extracted, filename, uploaded_at)
               VALUES (?, ?, ?, ?, datetime('now'))""",
            (client_id, doc_type, json.dumps(data), filename),
        )
        _merge_unified(conn, client_id, doc_type, data)
        conn.commit()


def _merge_unified(
    conn: sqlite3.Connection,
    client_id: str,
    doc_type: str,
    data: dict,
) -> None:
    row = conn.execute(
        "SELECT income, tax, assets FROM unified_records WHERE client_id = ?",
        (client_id,),
    ).fetchone()

    income = json.loads(row[0]) if row and row[0] else {}
    tax    = json.loads(row[1]) if row and row[1] else {}
    assets = json.loads(row[2]) if row and row[2] else {}

    sections = DOC_SECTIONS.get(doc_type, [])
    if "income" in sections:
        income[doc_type] = data
    if "tax" in sections:
        tax[doc_type] = data
    if "assets" in sections:
        assets[doc_type] = data

    conn.execute(
        """INSERT INTO unified_records (client_id, income, tax, assets, updated_at)
           VALUES (?, ?, ?, ?, datetime('now'))
           ON CONFLICT(client_id) DO UPDATE SET
               income=excluded.income,
               tax=excluded.tax,
               assets=excluded.assets,
               updated_at=excluded.updated_at""",
        (client_id, json.dumps(income), json.dumps(tax), json.dumps(assets)),
    )


def get_unified(client_id: str) -> dict | None:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT income, tax, assets, updated_at FROM unified_records WHERE client_id = ?",
            (client_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "client_id": client_id,
        "income":     json.loads(row[0]) if row[0] else {},
        "tax":        json.loads(row[1]) if row[1] else {},
        "assets":     json.loads(row[2]) if row[2] else {},
        "updated_at": row[3],
    }


def log_activity(
    client_id: str,
    doc_type: str | None,
    filename: str | None,
    interaction: LLMInteraction,
    document_note: str,
) -> None:
    """Persist one LLM call's prompt + output to the activity log (no file bytes)."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """INSERT INTO llm_activity
               (client_id, doc_type, filename, step, model, prompt, document_note,
                json_schema, raw_output, input_tokens, output_tokens, latency_ms, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            (
                client_id, doc_type, filename,
                interaction.step, interaction.model,
                interaction.prompt, document_note,
                json.dumps(interaction.json_schema),
                interaction.raw_output,
                interaction.input_tokens, interaction.output_tokens,
                interaction.latency_ms,
            ),
        )
        conn.commit()


def list_activity(client_id: str) -> list[dict]:
    """Return LLM activity for a client, oldest first (chronological order)."""
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT id, doc_type, filename, step, model, prompt, document_note,
                      json_schema, raw_output, input_tokens, output_tokens, latency_ms, created_at
               FROM llm_activity
               WHERE client_id = ?
               ORDER BY created_at ASC, id ASC""",
            (client_id,),
        ).fetchall()
    return [
        {
            "id":            r[0],
            "doc_type":      r[1],
            "filename":      r[2],
            "step":          r[3],
            "model":         r[4],
            "prompt":        r[5],
            "document_note": r[6],
            "json_schema":   json.loads(r[7]),
            "raw_output":    r[8],
            "input_tokens":  r[9],
            "output_tokens": r[10],
            "latency_ms":    r[11],
            "created_at":    r[12],
        }
        for r in rows
    ]


def list_doc_records(client_id: str) -> list[dict]:
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """SELECT dr.doc_type, dr.extracted, dr.uploaded_at, dr.filename,
                      df.media_type
               FROM doc_records dr
               LEFT JOIN doc_files df
                 ON df.client_id = dr.client_id AND df.doc_type = dr.doc_type
               WHERE dr.client_id = ?
               ORDER BY dr.uploaded_at DESC""",
            (client_id,),
        ).fetchall()
    return [
        {
            "doc_type":    r[0],
            "data":        json.loads(r[1]),
            "uploaded_at": r[2],
            "filename":    r[3],
            "has_file":    r[4] is not None,
            "media_type":  r[4],
        }
        for r in rows
    ]


def save_doc_file(
    client_id: str,
    doc_type: str,
    filename: str | None,
    media_type: str,
    content: bytes,
) -> None:
    """Persist raw document bytes for demo-mode file preview (not used in production)."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """INSERT OR REPLACE INTO doc_files
               (client_id, doc_type, filename, media_type, content, uploaded_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))""",
            (client_id, doc_type, filename, media_type, content),
        )
        conn.commit()


def get_doc_file(client_id: str, doc_type: str) -> dict | None:
    """Return stored file bytes and metadata for a document, or None if not retained."""
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            """SELECT filename, media_type, content FROM doc_files
               WHERE client_id = ? AND doc_type = ?""",
            (client_id, doc_type),
        ).fetchone()
    if not row:
        return None
    return {"filename": row[0], "media_type": row[1], "content": row[2]}


def clear_all() -> dict[str, int]:
    """Delete all rows from all tables. Returns deleted row counts per table."""
    with sqlite3.connect(DB_PATH) as conn:
        doc_count      = conn.execute("DELETE FROM doc_records").rowcount
        unified_count  = conn.execute("DELETE FROM unified_records").rowcount
        activity_count = conn.execute("DELETE FROM llm_activity").rowcount
        files_count    = conn.execute("DELETE FROM doc_files").rowcount
        conn.commit()
    return {
        "doc_records":     doc_count,
        "unified_records": unified_count,
        "llm_activity":    activity_count,
        "doc_files":       files_count,
    }
