"""Pydantic models for document classification and per-type extraction.

Each extraction model carries two meta-fields used for advisor review:
  - extraction_confidence: overall 0-1 score for the whole document
  - low_confidence_fields: list of field names the model was uncertain about

Field descriptions are intentionally advisor-meaningful and sent to Claude
during extraction (via messages.parse), improving extraction accuracy.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Document type enum — matches the six types in scope for the POC
# ---------------------------------------------------------------------------

class DocType(str, Enum):
    FORM_1040 = "form_1040"
    W2 = "w2"
    BROKERAGE_STATEMENT = "brokerage_statement"
    RETIREMENT_STATEMENT = "retirement_statement"
    PAY_STUB = "pay_stub"
    FORM_1099 = "form_1099"


class ClassificationResult(BaseModel):
    doc_type: DocType
    confidence: float = Field(ge=0.0, le=1.0, description="Classification confidence 0-1")


# ---------------------------------------------------------------------------
# Sub-models shared across extraction schemas
# ---------------------------------------------------------------------------

class Holding(BaseModel):
    """A single security position in a brokerage account."""
    symbol: Optional[str] = Field(
        default=None,
        description="Ticker symbol or security identifier (e.g. VTI, VTSAX)",
    )
    quantity: Optional[float] = Field(
        default=None,
        description="Number of shares or units held",
    )
    market_value: Optional[float] = Field(
        default=None,
        description="Current market value of the position at statement date",
    )
    cost_basis: Optional[float] = Field(
        default=None,
        description="Total cost basis (original purchase price) of the position",
    )


class LineItem(BaseModel):
    """A named dollar-amount line (deduction or tax) from a pay stub."""
    name: str = Field(description="Label of the deduction or tax line (e.g. '401k', 'Federal Tax')")
    amount: float = Field(description="Dollar amount of this deduction or tax")


# ---------------------------------------------------------------------------
# Per-document extraction schemas
# ---------------------------------------------------------------------------

class W2Extraction(BaseModel):
    """Extracted fields from IRS Form W-2 (Wage and Tax Statement)."""
    employer_name: Optional[str] = Field(
        default=None,
        description="Legal name of the employer as printed on the W-2",
    )
    employer_ein: Optional[str] = Field(
        default=None,
        description="Employer's federal tax identification number (EIN), e.g. 12-3456789",
    )
    wages_box1: Optional[float] = Field(
        default=None,
        description="Box 1 — total taxable wages, tips, and other compensation",
    )
    federal_withholding_box2: Optional[float] = Field(
        default=None,
        description="Box 2 — federal income tax withheld by the employer",
    )
    social_security_wages: Optional[float] = Field(
        default=None,
        description="Box 3 — wages subject to Social Security tax (capped at annual SSA limit)",
    )
    medicare_wages: Optional[float] = Field(
        default=None,
        description="Box 5 — wages subject to Medicare tax (no cap; includes 401k deferrals)",
    )
    tax_year: Optional[int] = Field(
        default=None,
        description="Tax year this W-2 covers (e.g. 2024)",
    )
    extraction_confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Overall AI confidence score for this extraction (0.0–1.0)",
    )
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Field names where the AI was uncertain; flagged for advisor review",
    )


class Form1040Extraction(BaseModel):
    """Extracted fields from IRS Form 1040 (US Individual Income Tax Return)."""
    tax_year: Optional[int] = Field(
        default=None,
        description="Tax year of the return (e.g. 2024)",
    )
    filing_status: Optional[str] = Field(
        default=None,
        description="Filing status — Single, Married Filing Jointly (MFJ), Married Filing Separately (MFS), Head of Household (HOH), or Qualifying Widow(er)",
    )
    agi: Optional[float] = Field(
        default=None,
        description="Line 11 — Adjusted Gross Income; gross income minus above-the-line deductions",
    )
    taxable_income: Optional[float] = Field(
        default=None,
        description="Line 15 — taxable income after standard or itemized deductions",
    )
    total_tax: Optional[float] = Field(
        default=None,
        description="Line 24 — total tax liability for the year",
    )
    total_payments: Optional[float] = Field(
        default=None,
        description="Line 33 — sum of withholding, estimated tax payments, and credits",
    )
    refund_or_owed: Optional[float] = Field(
        default=None,
        description="Positive = refund amount (Line 35a); negative = balance due (Line 37)",
    )
    extraction_confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Overall AI confidence score for this extraction (0.0–1.0)",
    )
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Field names where the AI was uncertain; flagged for advisor review",
    )


class BrokerageStatementExtraction(BaseModel):
    """Extracted fields from a taxable brokerage account statement."""
    custodian: Optional[str] = Field(
        default=None,
        description="Brokerage firm or custodian name (e.g. Vanguard, Fidelity, Schwab)",
    )
    account_number_last4: Optional[str] = Field(
        default=None,
        description="Last 4 digits of the account number only — never store the full number",
    )
    statement_period: Optional[str] = Field(
        default=None,
        description="Date range this statement covers (e.g. '2024-11-01 to 2024-11-30')",
    )
    total_account_value: Optional[float] = Field(
        default=None,
        description="Total portfolio market value at the end of the statement period",
    )
    holdings: list[Holding] = Field(
        default_factory=list,
        description="Individual security positions held in the account at statement date",
    )
    extraction_confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Overall AI confidence score for this extraction (0.0–1.0)",
    )
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Field names where the AI was uncertain; flagged for advisor review",
    )


class RetirementStatementExtraction(BaseModel):
    """Extracted fields from a tax-advantaged retirement account statement."""
    plan_type: Optional[str] = Field(
        default=None,
        description="Account type — 401k, 403b, IRA, Roth IRA, or SEP-IRA",
    )
    custodian: Optional[str] = Field(
        default=None,
        description="Plan administrator or custodian name (e.g. Fidelity, Vanguard, TIAA)",
    )
    account_number_last4: Optional[str] = Field(
        default=None,
        description="Last 4 digits of the account number only — never store the full number",
    )
    balance: Optional[float] = Field(
        default=None,
        description="Total account balance at the end of the statement period",
    )
    ytd_contributions: Optional[float] = Field(
        default=None,
        description="Year-to-date employee contributions to the account",
    )
    employer_match: Optional[float] = Field(
        default=None,
        description="Year-to-date employer matching contributions",
    )
    extraction_confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Overall AI confidence score for this extraction (0.0–1.0)",
    )
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Field names where the AI was uncertain; flagged for advisor review",
    )


class PayStubExtraction(BaseModel):
    """Extracted fields from an employer pay stub or earnings statement."""
    employer_name: Optional[str] = Field(
        default=None,
        description="Name of the employer issuing the pay stub",
    )
    pay_period: Optional[str] = Field(
        default=None,
        description="Pay period dates covered by this stub (e.g. '2024-12-01 to 2024-12-15')",
    )
    gross_pay: Optional[float] = Field(
        default=None,
        description="Total gross earnings (before deductions) this pay period",
    )
    net_pay: Optional[float] = Field(
        default=None,
        description="Take-home pay after all pre-tax deductions, taxes, and post-tax deductions",
    )
    ytd_gross: Optional[float] = Field(
        default=None,
        description="Year-to-date gross earnings as of this pay period",
    )
    pre_tax_deductions: list[LineItem] = Field(
        default_factory=list,
        description="Pre-tax deductions reducing taxable income (e.g. 401k deferral, health insurance, FSA)",
    )
    taxes: list[LineItem] = Field(
        default_factory=list,
        description="Tax withholdings itemized by type (federal, state, Social Security, Medicare)",
    )
    extraction_confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Overall AI confidence score for this extraction (0.0–1.0)",
    )
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Field names where the AI was uncertain; flagged for advisor review",
    )


class Form1099Extraction(BaseModel):
    """Extracted fields from IRS Form 1099 (INT, DIV, or R)."""
    form_subtype: Optional[str] = Field(
        default=None,
        description="1099 variant — INT (interest income), DIV (dividends and distributions), or R (retirement distributions)",
    )
    payer_name: Optional[str] = Field(
        default=None,
        description="Name of the entity paying the income (bank, broker, or retirement plan)",
    )
    recipient_last4: Optional[str] = Field(
        default=None,
        description="Last 4 digits of the recipient's SSN or TIN — never store the full number",
    )
    amounts: dict[str, float] = Field(
        default_factory=dict,
        description="Box-by-box dollar amounts from the form, keyed by box label (e.g. 'box_1_interest': 1842.56)",
    )
    extraction_confidence: float = Field(
        default=1.0, ge=0.0, le=1.0,
        description="Overall AI confidence score for this extraction (0.0–1.0)",
    )
    low_confidence_fields: list[str] = Field(
        default_factory=list,
        description="Field names where the AI was uncertain; flagged for advisor review",
    )


# ---------------------------------------------------------------------------
# Registry: DocType → extraction schema class
# ---------------------------------------------------------------------------

EXTRACTION_SCHEMA_MAP: dict[DocType, type] = {
    DocType.W2: W2Extraction,
    DocType.FORM_1040: Form1040Extraction,
    DocType.BROKERAGE_STATEMENT: BrokerageStatementExtraction,
    DocType.RETIREMENT_STATEMENT: RetirementStatementExtraction,
    DocType.PAY_STUB: PayStubExtraction,
    DocType.FORM_1099: Form1099Extraction,
}
