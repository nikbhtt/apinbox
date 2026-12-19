"""Optional LLM help. Any client works if it has complete(prompt) -> str. Answers are only used when grounded:
an extracted value must appear in the email text, and a label must be one of the known labels."""
from __future__ import annotations

import json
import re
from typing import Protocol

from .classify import LABELS
from .extract import Fields, parse_amount, to_date
from .mail import Message


class LLM(Protocol):
    def complete(self, prompt: str) -> str: ...


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


def llm_label(llm: LLM, msg: Message) -> str | None:
    prompt = (f"Classify this email for an accounts payable team as one of {', '.join(LABELS)}. "
              f'Answer as JSON {{"label": "..."}}.\n\nSubject: {msg.subject}\n\n{msg.all_text[:4000]}')
    label = str(_json(llm.complete(prompt)).get("label", "")).strip().lower()
    return label if label in LABELS else None


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def llm_fill(llm: LLM, text: str, f: Fields) -> list[str]:
    """Ask for missing fields; keep only values that can be found in the text. Returns notes on rejected values."""
    missing = [k for k in ("invoice_no", "amount", "invoice_date", "due_date") if getattr(f, k) in ("", None)]
    if not missing:
        return []
    prompt = (f"Extract {', '.join(missing)} from this invoice email. Copy values exactly as written. "
              f"Answer as JSON with those keys and null when absent.\n\n{text[:6000]}")
    data = _json(llm.complete(prompt))
    flat, notes = re.sub(r"\s+", " ", text).lower(), []
    for k in missing:
        v = data.get(k)
        if v in (None, ""):
            continue
        v = str(v).strip()
        if k == "amount":
            amt = parse_amount(re.sub(r"[^\d.,]", "", v))
            raw_digits = _digits(v.split(".")[0])
            if amt is None or not raw_digits or raw_digits not in _digits(text):
                notes.append(f"LLM amount {v!r} not found in the email: ignored")
                continue
            f.amount = amt
            f.currency = f.currency or ("INR" if re.search(r"₹|rs|inr", v, re.I) else "")
        elif k in ("invoice_date", "due_date"):
            d = to_date(v)
            if d is None or v.lower() not in flat:
                notes.append(f"LLM {k} {v!r} not found in the email: ignored")
                continue
            setattr(f, k, d)
        else:
            if v.lower() not in flat:
                notes.append(f"LLM {k} {v!r} not found in the email: ignored")
                continue
            setattr(f, k, v)
        f.source[k] = "llm"
        f.evidence[k] = "LLM, value found in email text"
    return notes
