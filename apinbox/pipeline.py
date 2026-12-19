"""Mailbox in, three lists out: invoices ready for AP, items a person must review (with reasons), and ignored mail."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .classify import classify
from .extract import extract
from .llm import llm_fill
from .mail import Message
from .vendors import Vendor, match_vendor

BANK_CHANGE = re.compile(r"(new|updated|changed?|revised)\s+(bank|banking|account|remittance)\s+(details|account|information|"
                         r"number|instructions)|change (of|in) bank|bank details have changed|update your records with "
                         r"(our|the) new", re.I)
URGENT = re.compile(r"\b(urgent(ly)?|immediately|today itself|within the hour|before end of day)\b", re.I)


@dataclass
class Item:
    file: str
    received: str
    sender: str
    subject: str
    label: str
    confidence: float
    vendor_id: str = ""
    vendor_name: str = ""
    invoice_no: str = ""
    amount: Decimal | None = None
    currency: str = ""
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str = ""
    status: str = "ready"  # ready, review, ignored
    severity: str = ""  # high for possible fraud
    reasons: list[str] = field(default_factory=list)
    priority: str = ""
    extracted_by: str = ""
    evidence: dict = field(default_factory=dict)

    def flag(self, reason: str, high: bool = False):
        self.status = "review"
        self.reasons.append(reason)
        if high:
            self.severity = "high"

    def row(self) -> dict:
        return {"status": self.status, "severity": self.severity, "label": self.label, "vendor_id": self.vendor_id,
                "vendor": self.vendor_name, "invoice_no": self.invoice_no,
                "amount": f"{self.amount:.2f}" if self.amount is not None else "", "currency": self.currency,
                "invoice_date": self.invoice_date.isoformat() if self.invoice_date else "",
                "due_date": self.due_date.isoformat() if self.due_date else "", "priority": self.priority,
                "po_number": self.po_number, "reasons": "; ".join(self.reasons), "extracted_by": self.extracted_by,
                "sender": self.sender, "received": self.received, "subject": self.subject, "file": self.file}


def load_ledger(path) -> set[tuple[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return {(r["vendor_id"].strip(), r["invoice_no"].strip().upper()) for r in csv.DictReader(fh)}


def process(messages: list[Message], vendors: list[Vendor], today: date, ledger: set | None = None, llm=None,
            due_soon_days: int = 7) -> list[Item]:
    ledger = ledger or set()
    seen: dict[tuple, str] = {}
    items = []
    for m in sorted(messages, key=lambda m: (m.date, m.path)):
        text = m.all_text
        f = extract(text)
        lab = classify(m, bool(f.invoice_no), f.amount is not None, llm=llm)
        it = Item(m.path, m.date, m.sender, m.subject, lab.label, lab.confidence)
        if lab.source == "llm":
            it.reasons.append("label from LLM (rules unsure)")
        if lab.label in ("noise", "remittance"):
            known = match_vendor(vendors, m.domain)
            if lab.label == "noise" and lab.confidence < 0.5 and known.how == "domain":
                it.vendor_id, it.vendor_name = known.vendor.id, known.vendor.name
                it.flag("unclear mail from a known vendor: open and decide")
                items.append(it)
                continue
            it.status = "ignored"
            it.reasons.append("newsletter or promotion" if lab.label == "noise" else "payment confirmation, no action")
            items.append(it)
            continue
        notes = llm_fill(llm, text, f) if llm is not None and lab.label == "invoice" else []
        vm = match_vendor(vendors, m.domain, m.sender_name)
        v = vm.vendor
        if v and f.due_date is None and f.invoice_date and v.terms_days is not None:
            from datetime import timedelta
            f.due_date = f.invoice_date + timedelta(days=v.terms_days)
            f.evidence["due_date"] = f"invoice date + vendor terms ({v.terms_days} days)"
        it.vendor_id, it.vendor_name = (v.id, v.name) if v else ("", m.sender_name or m.domain)
        it.invoice_no, it.amount, it.currency = f.invoice_no, f.amount, f.currency
        it.invoice_date, it.due_date, it.po_number, it.evidence = f.invoice_date, f.due_date, f.po_number, f.evidence
        it.extracted_by = ",".join(sorted(set(f.source.values()))) or "-"
        it.reasons += notes

        # mail types that always need a person
        if lab.label == "credit_note":
            it.flag("credit note: apply against the original invoice, do not pay")
        elif lab.label == "statement":
            it.flag("vendor statement: reconcile against the ledger")
        elif lab.label == "reminder":
            known = v and f.invoice_no and (v.id, f.invoice_no.upper()) in ledger
            it.flag("payment reminder for an invoice already in the ledger: check payment status" if known
                    else "payment reminder: original invoice not found, ask the vendor for it")
        if lab.confidence < 0.5 and lab.source != "llm":
            it.flag(f"unsure what this is ({lab.confidence:.2f})")

        # sender and fraud checks
        if vm.how == "lookalike":
            it.flag(f"possible impersonation: {vm.detail}", high=True)
        elif vm.how == "name":
            it.flag(f"unknown sender domain: {vm.detail}", high=True)
        elif vm.how == "none":
            it.flag("vendor not in the vendor master")
        if m.reply_to and m.reply_to.rsplit("@", 1)[-1] != m.domain and \
                not (v and m.reply_to.rsplit("@", 1)[-1] in v.domains):
            it.flag(f"Reply-To goes to a different domain ({m.reply_to.rsplit('@', 1)[-1]})", high=True)
        if BANK_CHANGE.search(text):
            it.flag("asks to change bank details: confirm by phone on a number you already have before paying",
                    high=True)
        if URGENT.search(text) and it.severity == "high":
            it.reasons.append("pressure to pay urgently, a common fraud sign")
        if v and v.gstin:
            gstins = set(re.findall(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", text))
            if gstins and v.gstin not in gstins:
                it.flag(f"GSTIN on the invoice ({', '.join(sorted(gstins))}) differs from the vendor master", high=True)

        # completeness and duplicates (invoices)
        if lab.label == "invoice":
            for k, label in (("invoice_no", "invoice number"), ("amount", "amount"), ("due_date", "due date")):
                if getattr(f, k) in ("", None):
                    it.flag(f"{label} not found")
            unread = [f"{a.filename}: {a.note}" for a in m.attachments if a.note and not a.text]
            if unread and (not f.invoice_no or f.amount is None):
                it.flag("attachment not readable: " + "; ".join(unread))
            vid = v.id if v else m.domain
            if f.invoice_no:
                key = (vid, f.invoice_no.upper())
                if key in ledger:
                    it.flag("duplicate: this invoice number is already in the ledger")
                elif key in seen:
                    it.flag(f"duplicate: same invoice already received in {seen[key]}")
                else:
                    seen[key] = m.path.rsplit("/", 1)[-1]
            if f.amount is not None and f.invoice_date:
                k2 = (vid, "amt", str(f.amount), f.invoice_date)
                if k2 in seen and not any(r.startswith("duplicate") for r in it.reasons):
                    it.flag(f"possible duplicate: same vendor, amount and date as {seen[k2]}")
                seen.setdefault(k2, m.path.rsplit("/", 1)[-1])
        if it.due_date:
            days = (it.due_date - today).days
            it.priority = "overdue" if days < 0 else "due soon" if days <= due_soon_days else ""
        items.append(it)
    return items


def summary(items: list[Item]) -> dict:
    by = lambda s: [i for i in items if i.status == s]  # noqa: E731
    ready = by("ready")
    totals: dict[str, Decimal] = {}
    for i in ready:
        if i.amount is not None:
            totals[i.currency or "?"] = totals.get(i.currency or "?", Decimal(0)) + i.amount
    return {"messages": len(items), "ready": len(ready), "review": len(by("review")),
            "high_risk": sum(i.severity == "high" for i in items), "ignored": len(by("ignored")),
            "ready_totals": {k: f"{v:.2f}" for k, v in totals.items()},
            "due_soon_or_overdue": sum(i.priority in ("due soon", "overdue") for i in ready)}
