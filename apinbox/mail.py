"""Read .eml files: headers, readable body text and attachment text (txt, csv, html, and PDF when pypdf is installed)."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path


@dataclass
class Attachment:
    filename: str
    content_type: str
    size: int
    text: str = ""
    note: str = ""


@dataclass
class Message:
    path: str
    message_id: str
    sender_name: str
    sender: str
    reply_to: str
    subject: str
    date: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def domain(self) -> str:
        return self.sender.rsplit("@", 1)[-1].lower() if "@" in self.sender else ""

    @property
    def all_text(self) -> str:
        parts = [self.subject, self.body] + [a.text for a in self.attachments if a.text]
        return "\n".join(parts)


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</div>|</li>|</h\d>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", "  ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in s.splitlines() if line.strip())


def _pdf_text(data: bytes) -> tuple[str, str]:
    try:
        from io import BytesIO

        from pypdf import PdfReader
    except ImportError:
        return "", "PDF text needs: pip install 'apinbox[pdf]'"
    try:
        text = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(data)).pages)
    except Exception as e:  # a damaged PDF should not stop the batch
        return "", f"could not read PDF: {type(e).__name__}"
    return text, "" if text.strip() else "scanned PDF (no text layer): needs OCR"


def parse_eml(path) -> Message:
    raw = Path(path).read_bytes()
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    name, addr = parseaddr(str(msg.get("From", "")))
    _, reply = parseaddr(str(msg.get("Reply-To", "")))
    try:
        date = parsedate_to_datetime(str(msg["Date"])).date().isoformat() if msg["Date"] else ""
    except (TypeError, ValueError):
        date = ""
    plain, htm, atts = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        fname = part.get_filename()
        if fname or part.get_content_disposition() == "attachment":
            data = part.get_payload(decode=True) or b""
            a = Attachment(fname or "unnamed", ctype, len(data))
            if ctype == "application/pdf" or (fname or "").lower().endswith(".pdf"):
                a.text, a.note = _pdf_text(data)
            elif ctype.startswith("text/") or (fname or "").lower().endswith((".txt", ".csv", ".html", ".htm")):
                t = data.decode(part.get_content_charset() or "utf-8", errors="replace")
                a.text = html_to_text(t) if "html" in ctype or (fname or "").lower().endswith((".html", ".htm")) else t
            else:
                a.note = "attachment type not read (never opened or executed)"
            atts.append(a)
        elif ctype == "text/plain":
            plain.append(part.get_content())
        elif ctype == "text/html":
            htm.append(html_to_text(part.get_content()))
    body = "\n".join(plain + htm)  # HTML often carries the invoice table even when a plain part exists
    headers = {k.lower(): str(v) for k, v in msg.items() if k.lower() in ("list-unsubscribe", "precedence", "auto-submitted")}
    return Message(str(path), str(msg.get("Message-ID", "")).strip("<>"), name, addr.lower(), reply.lower(),
                   str(msg.get("Subject", "")), date, body, atts, headers)


def read_folder(folder) -> list[Message]:
    return [parse_eml(p) for p in sorted(Path(folder).rglob("*.eml"))]
