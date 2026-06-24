"""Generate synthetic sample PDFs for all six document types.

Produces realistic-looking (but entirely fake) documents with no real PII.
Output goes into samples/ in the project root.

Usage:
    uv run scripts/gen_samples.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer,
    HRFlowable,
)

OUT = Path(__file__).parent.parent / "samples"
OUT.mkdir(exist_ok=True)

W, H = letter
STYLES = getSampleStyleSheet()

# --------------------------------------------------------------------------
# Shared fake data
# --------------------------------------------------------------------------
CLIENT = "Jane M. Smith"
ADDR1  = "123 Maple Street"
ADDR2  = "Springfield, IL 62701"
SSN    = "XXX-XX-1234"
YEAR   = "2024"

EMPLOYER      = "Acme Corporation"
EMPLOYER_EIN  = "12-3456789"
EMPLOYER_ADDR = "500 Corporate Blvd, Chicago, IL 60601"

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _doc(path: Path) -> SimpleDocTemplate:
    return SimpleDocTemplate(str(path), pagesize=letter,
                             leftMargin=.8*inch, rightMargin=.8*inch,
                             topMargin=.8*inch, bottomMargin=.8*inch)


def _h1(text: str) -> Paragraph:
    s = ParagraphStyle("h1", parent=STYLES["Heading1"], fontSize=16, spaceAfter=4)
    return Paragraph(text, s)


def _h2(text: str) -> Paragraph:
    s = ParagraphStyle("h2", parent=STYLES["Heading2"], fontSize=11, spaceAfter=4)
    return Paragraph(text, s)


def _p(text: str, size: int = 9) -> Paragraph:
    s = ParagraphStyle("p", parent=STYLES["Normal"], fontSize=size, spaceAfter=2)
    return Paragraph(text, s)


def _sp(h: float = 0.15) -> Spacer:
    return Spacer(1, h * inch)


def _hr() -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.5, color=colors.grey)


def _table(data: list[list], col_widths=None, header_row=True) -> Table:
    t = Table(data, colWidths=col_widths)
    style = [
        ("FONTSIZE",   (0, 0), (-1, -1), 8),
        ("GRID",       (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#f8f9fa")]),
        ("VALIGN",     (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING",  (0, 0), (-1, -1), 5),
    ]
    if header_row:
        style += [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a5f")),
            ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
            ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
        ]
    t.setStyle(TableStyle(style))
    return t


def _box_table(rows: list[tuple[str, str, str, str]]) -> Table:
    """Two-column box layout: [(box_label, box_val, box_label2, box_val2), ...]"""
    data = [["Box", "Amount", "Box", "Amount"]] + list(rows)
    return _table(data, col_widths=[2.2*inch, 1.4*inch, 2.2*inch, 1.4*inch])


# --------------------------------------------------------------------------
# 1. W-2
# --------------------------------------------------------------------------

def gen_w2():
    path = OUT / "w2_jane_smith_2024.pdf"
    doc  = _doc(path)
    elems = [
        _h1("Form W-2  Wage and Tax Statement"),
        _p(f"Tax Year: {YEAR}", 10),
        _hr(), _sp(0.1),

        _h2("Employer Information"),
        _p(f"Name: {EMPLOYER}"),
        _p(f"EIN: {EMPLOYER_EIN}"),
        _p(f"Address: {EMPLOYER_ADDR}"),
        _sp(),

        _h2("Employee Information"),
        _p(f"Name: {CLIENT}"),
        _p(f"SSN: {SSN}"),
        _p(f"Address: {ADDR1}, {ADDR2}"),
        _sp(),

        _h2("Wage and Tax Information"),
        _box_table([
            ("1  Wages, tips, other comp.", "$87,500.00",   "2  Federal income tax withheld", "$14,875.00"),
            ("3  Social Security wages",    "$87,500.00",   "4  Social Security tax withheld", "$5,425.00"),
            ("5  Medicare wages",           "$87,500.00",   "6  Medicare tax withheld",        "$1,268.75"),
            ("12a  Code D (401k)",          "$7,500.00",    "13  Statutory employee",          ""),
            ("16  State wages (IL)",        "$87,500.00",   "17  State income tax",            "$4,287.50"),
        ]),
    ]
    doc.build(elems)
    print(f"  ✓ {path.name}")


# --------------------------------------------------------------------------
# 2. Form 1040
# --------------------------------------------------------------------------

def gen_1040():
    path = OUT / "form1040_jane_smith_2024.pdf"
    doc  = _doc(path)
    elems = [
        _h1("Form 1040  U.S. Individual Income Tax Return"),
        _p(f"Tax Year: January 1 – December 31, {YEAR}", 10),
        _hr(), _sp(0.1),

        _h2("Filing Information"),
        _table([
            ["Name", "SSN", "Filing Status"],
            [CLIENT, SSN, "Single"],
        ], col_widths=[2.8*inch, 1.8*inch, 1.8*inch]),
        _sp(),

        _h2("Income"),
        _table([
            ["Line", "Description", "Amount"],
            ["1a",  "Total wages (W-2)",             "$87,500.00"],
            ["2b",  "Taxable interest",               "$1,842.56"],
            ["3b",  "Ordinary dividends",             "$2,997.44"],
            ["11",  "Adjusted Gross Income (AGI)",    "$92,340.00"],
        ], col_widths=[0.5*inch, 3.5*inch, 1.8*inch]),
        _sp(),

        _h2("Tax and Payments"),
        _table([
            ["Line", "Description", "Amount"],
            ["15",  "Taxable income",                "$78,890.00"],
            ["24",  "Total tax",                     "$12,634.00"],
            ["25a", "Federal tax withheld (W-2)",    "$14,875.00"],
            ["27",  "Earned income credit",          "$0.00"],
            ["33",  "Total payments",                "$17,250.00"],
            ["35a", "Amount to be refunded",         "$4,616.00"],
        ], col_widths=[0.5*inch, 3.5*inch, 1.8*inch]),
    ]
    doc.build(elems)
    print(f"  ✓ {path.name}")


# --------------------------------------------------------------------------
# 3. Pay Stub
# --------------------------------------------------------------------------

def gen_pay_stub():
    path = OUT / "paystub_jane_smith_dec2024.pdf"
    doc  = _doc(path)
    elems = [
        _h1("Earnings Statement"),
        _p(f"Pay Period: December 1, 2024 – December 15, 2024", 10),
        _p(f"Pay Date: December 20, 2024", 10),
        _hr(), _sp(0.1),

        _h2("Employee"),
        _p(f"{CLIENT}  |  SSN: {SSN}"),
        _p(f"Employer: {EMPLOYER}"),
        _sp(),

        _h2("Earnings"),
        _table([
            ["Type",      "Hours", "Rate",    "Current",   "YTD"],
            ["Regular",   "80",    "$42.07",  "$3,365.38", "$87,500.00"],
            ["Overtime",  "0",     "$63.10",  "$0.00",     "$0.00"],
            ["TOTAL",     "",      "",         "$3,365.38", "$87,500.00"],
        ], col_widths=[1.6*inch, 0.8*inch, 1*inch, 1.2*inch, 1.6*inch]),
        _sp(),

        _h2("Pre-Tax Deductions"),
        _table([
            ["Deduction",           "Current",  "YTD"],
            ["401(k) Contribution", "$168.27",  "$7,500.00"],
            ["Medical Insurance",   "$215.00",  "$5,375.00"],
            ["Dental Insurance",    "$18.00",   "$450.00"],
            ["FSA",                 "$96.15",   "$2,500.00"],
            ["TOTAL",               "$497.42",  "$15,825.00"],
        ], col_widths=[2.8*inch, 1.4*inch, 2*inch]),
        _sp(),

        _h2("Taxes"),
        _table([
            ["Tax",                   "Current",  "YTD"],
            ["Federal Income Tax",    "$526.18",  "$14,875.00"],
            ["Illinois State Tax",    "$162.35",  "$4,287.50"],
            ["Social Security",       "$208.65",  "$5,425.00"],
            ["Medicare",              "$48.80",   "$1,268.75"],
            ["TOTAL",                 "$945.98",  "$25,856.25"],
        ], col_widths=[2.8*inch, 1.4*inch, 2*inch]),
        _sp(),

        _h2("Net Pay"),
        _table([
            ["Gross Pay", "Pre-Tax Deductions", "Taxes", "Net Pay"],
            ["$3,365.38", "($497.42)", "($945.98)", "$1,921.98"],
        ], col_widths=[1.6*inch, 2.1*inch, 1.3*inch, 1.2*inch]),
    ]
    doc.build(elems)
    print(f"  ✓ {path.name}")


# --------------------------------------------------------------------------
# 4. Brokerage Statement
# --------------------------------------------------------------------------

def gen_brokerage():
    path = OUT / "brokerage_vanguard_nov2024.pdf"
    doc  = _doc(path)
    elems = [
        _h1("Brokerage Account Statement"),
        _p("Vanguard Investments  |  Brokerage Account  xxxx-xx-7842", 10),
        _p(f"Statement Period: November 1, 2024 – November 30, 2024", 10),
        _hr(), _sp(0.1),

        _h2("Account Holder"),
        _p(f"{CLIENT}  |  {ADDR1}, {ADDR2}"),
        _sp(),

        _h2("Account Summary"),
        _table([
            ["Opening Balance",  "Dividends Received", "Change in Value", "Closing Balance"],
            ["$121,340.00",      "$485.50",            "$5,674.50",        "$127,500.00"],
        ], col_widths=[1.65*inch]*4),
        _sp(),

        _h2("Portfolio Holdings"),
        _table([
            ["Symbol", "Description",               "Qty",   "Price",   "Mkt Value",   "Cost Basis", "Gain/Loss"],
            ["VTI",    "Vanguard Total Stock ETF",   "125",  "$220.00", "$27,500.00",  "$18,250.00", "+$9,250.00"],
            ["VXUS",   "Vanguard Total Intl ETF",    "200",  "$79.00",  "$15,800.00",  "$12,400.00", "+$3,400.00"],
            ["BND",    "Vanguard Total Bond ETF",    "150",  "$76.50",  "$11,475.00",  "$12,000.00", "($525.00)"],
            ["VTSAX",  "Vanguard Total Stock Idx",   "850",  "$85.56",  "$72,726.00",  "$52,000.00", "+$20,726.00"],
            ["",       "TOTAL",                       "",     "",        "$127,501.00", "$94,650.00", "+$32,851.00"],
        ], col_widths=[0.65*inch, 2.0*inch, 0.5*inch, 0.65*inch, 1.1*inch, 1.1*inch, 1.0*inch]),
    ]
    doc.build(elems)
    print(f"  ✓ {path.name}")


# --------------------------------------------------------------------------
# 5. Retirement Statement (401k)
# --------------------------------------------------------------------------

def gen_retirement():
    path = OUT / "retirement_fidelity_401k_q3_2024.pdf"
    doc  = _doc(path)
    elems = [
        _h1("401(k) Retirement Plan Statement"),
        _p("Fidelity Investments  |  Account: xxxx-xx-9012", 10),
        _p("Statement Period: July 1, 2024 – September 30, 2024", 10),
        _hr(), _sp(0.1),

        _h2("Participant"),
        _p(f"{CLIENT}  |  SSN: {SSN}"),
        _p(f"Plan: Acme Corporation 401(k) Retirement Plan"),
        _sp(),

        _h2("Account Balance Summary"),
        _table([
            ["Beginning Balance", "Employee Contributions", "Employer Match", "Investment Gain", "Ending Balance"],
            ["$164,280.00",       "$5,625.00",              "$2,812.50",       "$12,032.50",      "$184,750.00"],
        ], col_widths=[1.28*inch]*5),
        _sp(),

        _h2("Year-to-Date Summary"),
        _table([
            ["Category",                      "Amount"],
            ["YTD Employee Contributions",    "$22,500.00"],
            ["YTD Employer Match",            "$11,250.00"],
            ["YTD Investment Gain/(Loss)",    "$28,415.00"],
            ["Total YTD Additions",           "$62,165.00"],
        ], col_widths=[3.5*inch, 2*inch]),
        _sp(),

        _h2("Investment Allocation"),
        _table([
            ["Fund",                               "Balance",     "Allocation"],
            ["Fidelity 500 Index Fund (FXAIX)",    "$92,375.00",  "50%"],
            ["Fidelity Total Mkt Idx (FSKAX)",     "$46,187.50",  "25%"],
            ["Fidelity Intl Index (FSPSX)",        "$27,712.50",  "15%"],
            ["Fidelity US Bond Idx (FXNAX)",       "$18,475.00",  "10%"],
            ["TOTAL",                              "$184,750.00", "100%"],
        ], col_widths=[3.0*inch, 1.5*inch, 1.5*inch]),
    ]
    doc.build(elems)
    print(f"  ✓ {path.name}")


# --------------------------------------------------------------------------
# 6. Form 1099-INT
# --------------------------------------------------------------------------

def gen_1099():
    path = OUT / "form1099int_firstnational_2024.pdf"
    doc  = _doc(path)
    elems = [
        _h1("Form 1099-INT  Interest Income"),
        _p(f"Tax Year: {YEAR}", 10),
        _hr(), _sp(0.1),

        _h2("Payer"),
        _p("First National Bank"),
        _p("7890 Commerce Drive, Chicago, IL 60602"),
        _p("Payer TIN: 36-7654321"),
        _sp(),

        _h2("Recipient"),
        _p(f"{CLIENT}"),
        _p(f"{ADDR1}, {ADDR2}"),
        _p(f"Recipient TIN: {SSN}"),
        _sp(),

        _h2("Interest Income Detail"),
        _box_table([
            ("1  Interest income",                "$1,842.56", "2  Early withdrawal penalty",     "$0.00"),
            ("3  Interest on US savings bonds",   "$0.00",     "4  Federal income tax withheld",  "$368.51"),
            ("8  Tax-exempt interest",            "$0.00",     "9  Specified private act. bond",  "$0.00"),
            ("10 Market discount",                "$0.00",     "11 Bond premium",                 "$0.00"),
            ("13 Bond premium on tax-exempt",     "$0.00",     "17 State income tax withheld",    "$0.00"),
        ]),
    ]
    doc.build(elems)
    print(f"  ✓ {path.name}")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

if __name__ == "__main__":
    print(f"Generating synthetic sample PDFs in {OUT}/")
    gen_w2()
    gen_1040()
    gen_pay_stub()
    gen_brokerage()
    gen_retirement()
    gen_1099()
    print(f"\nDone — {len(list(OUT.glob('*.pdf')))} PDFs in {OUT}/")
