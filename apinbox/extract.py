"""Rule-based field extraction for invoices: number, amounts, dates, PO, GSTIN. Every value keeps the line it came from."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
CUR = r"(?P<cur>₹|Rs\.?|INR|USD|US\$|\$|EUR|€|GBP|£)"
NUM = r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
AMOUNT_RE = re.compile(rf"{CUR}\s*{NUM}|{NUM.replace('?P<num>', '?P<num2>')}\s*(?P<cur2>INR|USD|EUR|GBP)\b", re.I)
CUR_CODE = {"₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR", "usd": "USD", "us$": "USD", "$": "USD",
            "eur": "EUR", "€": "EUR", "gbp": "GBP", "£": "GBP"}
TOTAL_WORDS = re.compile(r"(amount due|balance due|total due|total payable|amount payable|grand total|invoice total|"
                         r"total amount|net payable|total)", re.I)
NOT_TOTAL = re.compile(r"(sub\s*-?total|tax|gst|vat|cgst|sgst|igst|discount|shipping|paid to date|previous)", re.I)
INV_NO_RE = re.compile(r"\b(?:invoice|inv|bill)\s*(?:no\.?|number|num|#)\s*[:#.]?\s*([A-Z0-9][A-Z0-9\-/]{2,24})", re.I)
INV_NO_SUBJECT_RE = re.compile(r"\binvoice\s+([A-Z]{1,6}[\-/]?\d[\w\-/]{1,20})", re.I)
PO_RE = re.compile(r"\b(?:PO|P\.O\.|purchase order)\s*(?:no\.?|number|#)?\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]{2,20})", re.I)
GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3})[a-z]*,?\s+(\d{4})\b"), "d_mon_y"),
    (re.compile(r"\b([A-Za-z]{3})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b"), "mon_d_y"),
]
INV_DATE_WORDS = re.compile(r"(invoice date|date of issue|issue date|bill date|dated|invoice dt)", re.I)
DUE_WORDS = re.compile(r"(due date|payment due|due on|due by|pay by|payable by|due:|\bdue\b.*\bby\b)", re.I)
TERMS_RE = re.compile(r"\b(?:net|payment terms:?\s*(?:net)?)\s*(\d{1,3})\b(?:\s*days)?", re.I)


@dataclass
class Fields:
    invoice_no: str = ""
    amount: Decimal | None = None
    currency: str = ""
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str = ""
    gstin: str = ""
    terms_days: int | None = None
    evidence: dict[str, str] = field(default_factory=dict)
    source: dict[str, str] = field(default_factory=dict)  # field -> "rules" or "llm"


def parse_amount(num: str) -> Decimal | None:
    try:
        return Decimal(num.replace(",", ""))
    except InvalidOperation:
        return None


def find_dates(line: str) -> list[date]:
    out = []
    for rx, kind in DATE_PATTERNS:
        for m in rx.finditer(line):
            try:
                if kind == "ymd":
                    y, mo, d = map(int, m.groups())
                elif kind == "dmy":
                    d, mo, y = map(int, m.groups())  # Indian / UK order
                elif kind == "d_mon_y":
                    d, mo, y = int(m.group(1)), MONTHS.get(m.group(2)[:3].lower()), int(m.group(3))
                else:
                    mo, d, y = MONTHS.get(m.group(1)[:3].lower()), int(m.group(2)), int(m.group(3))
                if mo:
                    out.append(date(y, mo, d))
            except ValueError:
                continue
    return out


def _amounts(line: str):
    for m in AMOUNT_RE.finditer(line):
        cur = (m.group("cur") or m.group("cur2") or "").lower()
        val = parse_amount(m.group("num") or m.group("num2") or "")
        if val is not None and val > 0:
            yield CUR_CODE.get(cur, cur.upper()), val


def extract(text: str) -> Fields:
    f = Fields()
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    for l in lines:
        m = INV_NO_RE.search(l)
        if m and any(ch.isdigit() for ch in m.group(1)):
            f.invoice_no, f.evidence["invoice_no"] = m.group(1).rstrip(".,"), l
            break
    if not f.invoice_no:
        for l in lines:
            m = INV_NO_SUBJECT_RE.search(l)
            if m:
                f.invoice_no, f.evidence["invoice_no"] = m.group(1).rstrip(".,"), l
                break
    # amount: prefer the most specific "total due" line; fall back to the largest amount seen
    best = None
    for l in lines:
        found = list(_amounts(l))
        if not found:
            continue
        tw = TOTAL_WORDS.search(l)
        if tw and not NOT_TOTAL.search(l.replace(tw.group(0), "")):
            rank = 3 if re.search(r"due|payable|grand", tw.group(0), re.I) else 2
            cand = (rank, found[-1][1], found[-1][0], l)
        else:
            cand = (1, max(v for _, v in found), next(c for c, v in found if v == max(v for _, v in found)), l)
        if best is None or cand[:2] > best[:2]:
            best = cand
    if best:
        _, f.amount, f.currency, f.evidence["amount"] = best
    for l in lines:
        ds = find_dates(l)
        if ds and not f.invoice_date and INV_DATE_WORDS.search(l):
            f.invoice_date, f.evidence["invoice_date"] = ds[0], l
        if ds and not f.due_date and DUE_WORDS.search(l):
            f.due_date, f.evidence["due_date"] = ds[-1], l
    for l in lines:
        m = TERMS_RE.search(l)
        if m:
            f.terms_days, f.evidence["terms"] = int(m.group(1)), l
            break
    if not f.due_date and f.invoice_date and f.terms_days is not None:
        f.due_date = f.invoice_date + timedelta(days=f.terms_days)
        f.evidence["due_date"] = f"invoice date + net {f.terms_days}"
    for l in lines:
        m = PO_RE.search(l)
        if m and any(ch.isdigit() for ch in m.group(1)):
            f.po_number, f.evidence["po_number"] = m.group(1), l
            break
    m = GSTIN_RE.search(text)
    if m:
        f.gstin = m.group(0)
    for k in ("invoice_no", "amount", "invoice_date", "due_date", "po_number"):
        if k in f.evidence:
            f.source[k] = "rules"
    return f


def to_date(v) -> date | None:
    if isinstance(v, date):
        return v
    if not v:
        return None
    ds = find_dates(str(v))
    if ds:
        return ds[0]
    try:
        return datetime.fromisoformat(str(v)).date()
    except ValueError:
        return None
