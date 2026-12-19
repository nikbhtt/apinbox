"""Decide what kind of mail each message is. Scored keyword rules, with an optional LLM for unclear cases."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .mail import Message

LABELS = ("invoice", "credit_note", "reminder", "statement", "remittance", "noise")

RULES = {
    "invoice": [(r"\btax invoice\b", 3), (r"\binvoice\b", 2), (r"\bbill (?:no|number|for)\b", 2),
                (r"\bamount (?:due|payable)\b", 2), (r"\bdue date\b", 1), (r"\bplease (?:find|see) attached\b", 1)],
    "credit_note": [(r"\bcredit (?:note|memo)\b", 5)],
    "reminder": [(r"\b(?:overdue|past due)\b", 3), (r"\breminder\b", 3), (r"\b(?:final notice|outstanding)\b", 2)],
    "statement": [(r"\bstatement of account\b", 5), (r"\baccount statement\b", 4), (r"\bledger statement\b", 4)],
    "remittance": [(r"\b(?:remittance advice|payment advice|payment (?:received|confirmation)|we have (?:paid|transferred))\b", 5)],
    "noise": [(r"\b(?:newsletter|webinar|unsubscribe|% off|sale ends|limited time|offer|promo(?:tion)?|"
               r"black friday|new arrivals|survey)\b", 2)],
}
COMPILED = {k: [(re.compile(p, re.I), w) for p, w in v] for k, v in RULES.items()}


@dataclass
class Label:
    label: str
    confidence: float
    reasons: list[str]
    source: str = "rules"


def score(msg: Message, has_invoice_no: bool, has_amount: bool) -> dict[str, float]:
    text = msg.subject + "\n" + msg.body + "\n" + " ".join(a.filename for a in msg.attachments)
    s = {k: 0.0 for k in LABELS}
    for label, rules in COMPILED.items():
        for rx, w in rules:
            if rx.search(text):
                s[label] += w
    if any(re.search(r"inv(?:oice)?", a.filename, re.I) for a in msg.attachments):
        s["invoice"] += 2
    if has_invoice_no:
        s["invoice"] += 2
        s["reminder"] += 1 if s["reminder"] else 0
    if has_amount:
        s["invoice"] += 1
    if "list-unsubscribe" in msg.headers or msg.headers.get("precedence", "").lower() in ("bulk", "list"):
        s["noise"] += 4
    if s["reminder"] >= 4:
        s["invoice"] -= 2  # a reminder quotes the invoice; it is not a new bill
    if s["credit_note"]:
        s["invoice"] -= 2  # a credit note also says "invoice"; it must not be paid
    return s


def classify(msg: Message, has_invoice_no: bool, has_amount: bool, llm=None, min_conf: float = 0.5) -> Label:
    s = score(msg, has_invoice_no, has_amount)
    ranked = sorted(s.items(), key=lambda kv: -kv[1])
    (top, a), (_, b) = ranked[0], ranked[1]
    if a <= 0:
        top, conf = "noise", 0.3
    else:
        conf = round(min(1.0, (a - max(b, 0)) / max(a, 1) + 0.25 * (a >= 4)), 2)
    reasons = [f"{k}={v:g}" for k, v in ranked if v > 0][:3]
    if conf < min_conf and llm is not None:
        from .llm import llm_label
        got = llm_label(llm, msg)
        if got:
            return Label(got, 0.6, reasons + ["LLM decided an unclear case"], "llm")
    return Label(top, conf, reasons)
