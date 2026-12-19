import json
import sys
from datetime import date
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path

import pytest

from apinbox.classify import classify
from apinbox.cli import main
from apinbox.extract import extract, find_dates
from apinbox.llm import llm_fill
from apinbox.mail import parse_eml, read_folder
from apinbox.pipeline import process
from apinbox.vendors import Vendor, match_vendor

EX = Path(__file__).resolve().parent.parent / "examples"
sys.path.insert(0, str(EX))
import make_examples  # noqa: E402

VENDORS = [Vendor("V01", "Sharma Office Supplies", ("sharmaoffice.in",), "07AAACS1234A1Z5", 30),
           Vendor("V02", "CloudNest Hosting", ("cloudnest.io",), "", 15)]
TODAY = date(2026, 12, 18)


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    d = tmp_path_factory.mktemp("ex")
    make_examples.main(d)
    return d


def eml(tmp_path, frm, subject, body, name="m.eml", **headers):
    m = EmailMessage()
    m["From"], m["Subject"], m["Date"] = frm, subject, "Fri, 11 Dec 2026 10:00:00 +0530"
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    p = tmp_path / name
    p.write_bytes(bytes(m))
    return parse_eml(p)


def test_extracts_indian_invoice_fields_and_ignores_subtotal_and_tax():
    f = extract("Tax Invoice No: SOS/2526/1187\nInvoice Date: 02/12/2026\nSub-total: Rs. 38,500.00\n"
                "GST 18%: Rs. 6,930.00\nTotal Amount Due: Rs. 1,45,430.50\nPO No: PO-4471\nPayment terms: Net 30")
    assert (f.invoice_no, f.amount, f.currency) == ("SOS/2526/1187", Decimal("145430.50"), "INR")
    assert f.invoice_date == date(2026, 12, 2) and f.due_date == date(2027, 1, 1)  # net 30
    assert f.po_number == "PO-4471" and f.evidence["amount"].startswith("Total Amount Due")


def test_date_formats_and_usd_amounts():
    assert find_dates("due 2026-12-20, or Dec 20, 2026 or 20 December 2026 or 20/12/2026") == [date(2026, 12, 20)] * 4
    f = extract("Invoice CN-88213\nInvoice date 2026-12-04\nServers $1,100.00\nAmount due $1,240.00\nDue date 2026-12-20")
    assert (f.invoice_no, f.amount, f.currency, f.due_date) == ("CN-88213", Decimal("1240.00"), "USD", date(2026, 12, 20))


def test_reads_html_txt_and_pdf_attachments(example):
    msgs = {Path(m.path).stem: m for m in read_folder(example / "mail")}
    assert "Amount due $1,240.00" in msgs["02_cloudnest_invoice"].body.replace("  ", " ")
    assert "ML-77245" in msgs["03_metro_invoice_txt"].all_text
    pdf = msgs["04_brightclean_pdf"].attachments[0]
    assert pdf.filename.endswith(".pdf") and "BC-2026-0412" in pdf.text
    xlsx = msgs["15_pixel_xlsx_only"].attachments[0]
    assert xlsx.text == "" and "never opened" in xlsx.note


def test_classifier_separates_invoices_from_credit_notes_reminders_and_noise(tmp_path):
    inv = eml(tmp_path, "a@sharmaoffice.in", "Tax Invoice 77", "Invoice No: SOS-77\nAmount due Rs 100")
    cn = eml(tmp_path, "a@sharmaoffice.in", "Credit note", "Credit Note No: CN-1 against Invoice No: SOS-77\nRs 50", "c.eml")
    rem = eml(tmp_path, "a@sharmaoffice.in", "Payment reminder", "Invoice No: SOS-77 is overdue. Rs 100", "r.eml")
    news = eml(tmp_path, "n@news.example", "Webinar", "Join our webinar", "n.eml", List_Unsubscribe="<mailto:x@y>")
    labels = [classify(m, True, True).label for m in (inv, cn, rem)] + [classify(news, False, False).label]
    assert labels == ["invoice", "credit_note", "reminder", "noise"]


def test_vendor_matching_catches_lookalike_and_display_name_spoofing():
    assert match_vendor(VENDORS, "sharmaoffice.in").how == "domain"
    look = match_vendor(VENDORS, "sharrnaoffice.in")
    assert look.how == "lookalike" and look.vendor.id == "V01"
    assert match_vendor(VENDORS, "c1oudnest.io").how == "lookalike"
    assert match_vendor(VENDORS, "gmail.com", "Sharma Office Supplies").how == "name"
    assert match_vendor(VENDORS, "unrelated.example").how == "none"


def test_bank_change_and_reply_to_redirection_are_high_risk(tmp_path):
    a = eml(tmp_path, "Sharma <ap@sharmaoffice.in>", "Invoice SOS-9",
            "Invoice No: SOS-9\nInvoice Date: 01/12/2026\nTotal Amount Due: Rs 9,000.00\n"
            "Please note our new bank details. Pay urgently.", "a.eml")
    b = eml(tmp_path, "CloudNest <billing@cloudnest.io>", "Invoice CN-5",
            "Invoice CN-5\nInvoice date 2026-12-01\nAmount due $50.00\nDue date 2026-12-20", "b.eml",
            Reply_To="cloudnest.team@gmail.com")
    ia, ib = process([a, b], VENDORS, TODAY)
    assert ia.severity == "high" and any("bank details" in r for r in ia.reasons)
    assert any("urgently" in r for r in ia.reasons)
    assert ib.severity == "high" and "Reply-To" in ib.reasons[0]


def test_duplicates_within_batch_and_against_ledger_and_gstin_mismatch(tmp_path):
    body = "Invoice No: SOS-1\nInvoice Date: 01/12/2026\nTotal Amount Due: Rs 500.00\nNet 30"
    m1 = eml(tmp_path, "ap@sharmaoffice.in", "Invoice SOS-1", body, "1.eml")
    m2 = eml(tmp_path, "ap@sharmaoffice.in", "RE: Invoice SOS-1", body, "2.eml")
    m3 = eml(tmp_path, "ap@sharmaoffice.in", "Invoice SOS-0", body.replace("SOS-1", "SOS-0"), "3.eml")
    m4 = eml(tmp_path, "ap@sharmaoffice.in", "Invoice SOS-4", body.replace("SOS-1", "SOS-4") +
             "\nGSTIN 29AAACS9999A1Z1", "4.eml")
    items = process([m1, m2, m3, m4], VENDORS, TODAY, ledger={("V01", "SOS-0")})
    st = {i.invoice_no: i for i in items}
    assert st["SOS-1"].status in ("ready", "review")
    assert sum("duplicate: same invoice" in r for i in items for r in i.reasons) == 1
    assert any("already in the ledger" in r for r in st["SOS-0"].reasons)
    assert any("GSTIN" in r for r in st["SOS-4"].reasons) and st["SOS-4"].severity == "high"


def test_llm_fill_only_accepts_values_found_in_the_email():
    class FakeLLM:
        def complete(self, prompt):
            return json.dumps({"invoice_no": "INV-55", "amount": "Rs 12,500.00", "invoice_date": "3rd March 2026",
                               "due_date": "2027-01-31"})

    text = "Bill reference INV-55 raised on 3rd March 2026. Please remit twelve thousand five hundred: 12,500.00"
    f = extract(text)
    assert f.invoice_no == "" and f.amount is None
    notes = llm_fill(FakeLLM(), text, f)
    assert f.invoice_no == "INV-55" and f.amount == Decimal("12500.00") and f.source["amount"] == "llm"
    assert f.invoice_date == date(2026, 3, 3)
    assert f.due_date is None and any("due_date" in n for n in notes)  # invented date rejected


def test_end_to_end_example_mailbox(example, tmp_path, capsys):
    assert main(["run", "--mail", str(example / "mail"), "--vendors", str(example / "vendors.csv"),
                 "--ledger", str(example / "ledger.csv"), "--today", "2026-12-18", "-o", str(tmp_path)]) == 0
    s = json.loads((tmp_path / "summary.json").read_text())
    assert s == {"messages": 17, "ready": 4, "review": 10, "high_risk": 2, "ignored": 3,
                 "ready_totals": {"USD": "1240.00", "INR": "276710.00"}, "due_soon_or_overdue": 2}
    queue = (tmp_path / "ap_queue.csv").read_text()
    assert "CN-88213" in queue and "SOS/2526/1201" not in queue and "PPH/2026/0911" not in queue
    review = (tmp_path / "review.csv").read_text().splitlines()
    assert review[1].startswith("review,high") and ("impersonation" in review[1] or "Reply-To" in review[1])
    out = capsys.readouterr().out
    assert "4 invoices ready" in out and "2 high risk" in out


def test_unclear_mail_from_known_vendor_is_not_silently_ignored(example):
    items = {Path(i.file).stem: i for i in process(read_folder(example / "mail"),
                                                    [Vendor("V03", "Metro Logistics", ("metrologistics.co.in",))], TODAY)}
    docs = items["17_metro_documents"]
    assert docs.status == "review" and docs.vendor_id == "V03"
    assert items["12_newsletter"].status == "ignored" and items["13_promo"].status == "ignored"
    assert items["11_bank_remittance"].status == "ignored"
