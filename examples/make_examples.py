"""Write a made-up AP mailbox export (.eml), a vendor master and a ledger of booked invoices. Companies are fictional."""
from __future__ import annotations

import csv
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).parent
IST = timezone(timedelta(hours=5, minutes=30))

VENDORS = [
    ("V01", "Sharma Office Supplies", "sharmaoffice.in", "07AAACS1234A1Z5", 30),
    ("V02", "CloudNest Hosting", "cloudnest.io|billing.cloudnest.io", "", 15),
    ("V03", "Metro Logistics", "metrologistics.co.in", "06AABCM4321K1Z2", 45),
    ("V04", "BrightClean Facility Services", "brightclean.in", "", 30),
    ("V05", "Pixel Print House", "pixelprint.in", "", 30),
]
LEDGER = [("V05", "PPH/2026/0911"), ("V05", "PPH/2026/0950"), ("V03", "ML-77120")]


def tiny_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with a real text layer, written by hand so no PDF library is needed."""
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")  # noqa: E731
    stream = "BT /F1 11 Tf 50 780 Td 14 TL " + " ".join(f"({esc(l)}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def mail(name, frm, subject, body, when, html=None, attach=(), reply_to=None, headers=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = frm, "ap@acme-retail.example", subject
    m["Date"] = format_datetime(datetime(2026, 12, *when, tzinfo=IST))
    m["Message-ID"] = f"<{name}@example>"
    if reply_to:
        m["Reply-To"] = reply_to
    for k, v in (headers or {}).items():
        m[k] = v
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    for fname, data, maintype, subtype in attach:
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    return name, m


def build() -> list[tuple[str, EmailMessage]]:
    return [
        mail("01_sharma_invoice", "Sharma Office Supplies <accounts@sharmaoffice.in>", "Tax Invoice SOS/2526/1187",
             "Dear AP team,\n\nPlease find our tax invoice below.\n\nTax Invoice No: SOS/2526/1187\nInvoice Date: 02/12/2026\n"
             "GSTIN: 07AAACS1234A1Z5\nPO No: PO-4471\nSub-total: Rs. 38,500.00\nGST 18%: Rs. 6,930.00\n"
             "Total Amount Due: Rs. 45,430.00\nPayment terms: Net 30\n\nRegards,\nAccounts, Sharma Office Supplies", (3, 10, 5)),
        mail("02_cloudnest_invoice", "CloudNest Billing <billing@billing.cloudnest.io>", "Your CloudNest invoice CN-88213",
             "Your invoice CN-88213 is ready. Amount due USD 1,240.00 by Dec 20, 2026.", (4, 8, 0),
             html="<html><body><h2>Invoice CN-88213</h2><table><tr><td>Invoice date</td><td>2026-12-04</td></tr>"
                  "<tr><td>Dedicated servers (Dec)</td><td>$1,100.00</td></tr><tr><td>Backup storage</td><td>$140.00</td></tr>"
                  "<tr><td><b>Amount due</b></td><td><b>$1,240.00</b></td></tr><tr><td>Due date</td><td>2026-12-20</td></tr>"
                  "</table></body></html>"),
        mail("03_metro_invoice_txt", "Metro Logistics <billing@metrologistics.co.in>", "Invoice for November shipments",
             "Hello, invoice attached for November freight. Thanks.", (5, 11, 30),
             attach=[("ML-77245.txt", ("METRO LOGISTICS\nGSTIN 06AABCM4321K1Z2\nInvoice Number: ML-77245\n"
                                       "Invoice Date: 30-11-2026\nFreight charges Rs 1,12,000.00\nIGST Rs 20,160.00\n"
                                       "Grand Total INR 1,32,160.00\nDue Date: 21-12-2026\n").encode(), "text", "plain")]),
        mail("04_brightclean_pdf", "BrightClean Accounts <accounts@brightclean.in>", "Invoice BC-2026-0412",
             "Dear Sir/Madam, please see attached invoice for housekeeping services, December 2026.", (6, 9, 15),
             attach=[("BC-2026-0412.pdf", tiny_pdf(["BrightClean Facility Services", "Invoice No: BC-2026-0412",
                                                    "Invoice Date: 05 Dec 2026", "Housekeeping staff (6) Rs 84,000.00",
                                                    "Total Payable Rs 99,120.00", "Due by 04 Jan 2027"]),
                      "application", "pdf")]),
        mail("05_sharma_resend", "Sharma Office Supplies <accounts@sharmaoffice.in>", "RE: Tax Invoice SOS/2526/1187",
             "Resending in case you missed it.\n\nTax Invoice No: SOS/2526/1187\nInvoice Date: 02/12/2026\n"
             "Total Amount Due: Rs. 45,430.00\nPayment terms: Net 30", (9, 16, 40)),
        mail("06_lookalike_bank_change", "Sharma Office Supplies <accounts@sharrnaoffice.in>",
             "URGENT: updated bank details for invoice SOS/2526/1201",
             "Dear AP team,\n\nWe have changed our bank. Please update your records with our new bank details before "
             "releasing payment and pay urgently, today itself.\nNew account: 50200011223344, IFSC HDFC0001234\n\n"
             "Tax Invoice No: SOS/2526/1201\nInvoice Date: 10/12/2026\nTotal Amount Due: Rs. 2,85,600.00\nNet 30", (11, 18, 55)),
        mail("07_cloudnest_replyto", "CloudNest Billing <billing@cloudnest.io>", "Invoice CN-88301 - revised remittance instructions",
             "Invoice CN-88301\nInvoice date: 2026-12-11\nAmount due: USD 3,900.00\nDue date: 2026-12-26\n\n"
             "Please note our revised remittance instructions are attached; reply to this email to confirm.", (12, 7, 20),
             reply_to="cloudnest.billing.team@gmail.com"),
        mail("08_metro_credit_note", "Metro Logistics <billing@metrologistics.co.in>", "Credit Note CN/ML/0042 against invoice ML-77120",
             "Credit note for damaged consignment.\nCredit Note No: CN/ML/0042\nAgainst Invoice No: ML-77120\n"
             "Credit amount: Rs 6,500.00", (12, 12, 10)),
        mail("09_pixel_reminder", "Pixel Print House <accounts@pixelprint.in>", "Payment reminder: invoice PPH/2026/0950 overdue",
             "Gentle reminder that Invoice No: PPH/2026/0950 for Rs 18,880.00 was due on 30/11/2026 and is now overdue.", (13, 10, 0)),
        mail("10_brightclean_statement", "BrightClean Accounts <accounts@brightclean.in>", "Statement of account - November 2026",
             "Please find our statement of account for November. Closing balance Rs 1,98,240.00.", (14, 9, 0),
             attach=[("statement_nov.csv", b"date,ref,debit,credit\n2026-11-05,BC-2026-0388,99120,\n2026-11-28,PAY,,99120\n",
                      "text", "csv")]),
        mail("11_bank_remittance", "HDFC Bank <alerts@hdfcbank.example>", "Payment advice: NEFT to Pixel Print House",
             "Remittance advice: we have transferred Rs 23,600.00 to Pixel Print House against PPH/2026/0911.", (14, 13, 0)),
        mail("12_newsletter", "SaaS Weekly <news@saasweekly.example>", "This week: 7 ways to cut cloud costs",
             "Our newsletter. Join the webinar on invoice automation. Unsubscribe at any time.", (15, 6, 0),
             headers={"List-Unsubscribe": "<mailto:unsub@saasweekly.example>"}),
        mail("13_promo", "OfficeMart Deals <deals@officemart.example>", "Year-end sale: 50% off chairs",
             "Limited time offer! 50% off ergonomic chairs. Sale ends Sunday.", (15, 9, 0)),
        mail("14_unknown_vendor", "Zenith Interiors <accounts@zenithinteriors.example>", "Invoice ZI-1009",
             "Invoice No: ZI-1009\nInvoice Date: 12/12/2026\nAmount Due: Rs 3,40,000.00\nDue Date: 19/12/2026\n"
             "For office partition work.", (16, 11, 0)),
        mail("15_pixel_xlsx_only", "Pixel Print House <accounts@pixelprint.in>", "Invoice PPH/2026/1002",
             "Please see attached invoice.", (16, 15, 0),
             attach=[("PPH-2026-1002.xlsx", b"PK\x03\x04 not a real workbook", "application",
                      "vnd.openxmlformats-officedocument.spreadsheetml.sheet")]),
        mail("16_pixel_already_booked", "Pixel Print House <accounts@pixelprint.in>", "Invoice PPH/2026/0911",
             "Invoice No: PPH/2026/0911\nInvoice Date: 01/11/2026\nTotal Amount Due: Rs 23,600.00\nDue Date: 01/12/2026", (17, 10, 0)),
        mail("17_metro_documents", "Metro Logistics <ops@metrologistics.co.in>", "Documents for October",
             "Hi, sharing the documents we discussed on the call.", (17, 12, 0),
             attach=[("october_docs.zip", b"PK\x03\x04", "application", "zip")]),
    ]


def main(dest: Path = HERE) -> None:
    mail_dir = dest / "mail"
    mail_dir.mkdir(parents=True, exist_ok=True)
    for old in mail_dir.glob("*.eml"):
        old.unlink()
    for name, m in build():
        (mail_dir / f"{name}.eml").write_bytes(bytes(m))
    with open(dest / "vendors.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["vendor_id", "name", "domains", "gstin", "terms_days"])
        w.writerows(VENDORS)
    with open(dest / "ledger.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["vendor_id", "invoice_no"])
        w.writerows(LEDGER)


if __name__ == "__main__":
    main()
