# apinbox

Accounts-payable teams get invoices by email, mixed in with reminders, credit notes, statements, payment
advices and newsletters. Someone opens every mail, types the invoice into a sheet, and hopes they spot the
duplicate resend and the "we have changed our bank" email from a lookalike domain.

apinbox reads a mailbox export (`.eml` files), decides what each mail is, pulls out the invoice fields, checks
them against your vendor master and the invoices you have already booked, and writes three CSVs:

* `ap_queue.csv`: invoices that passed every check, sorted by due date, with "due soon" and "overdue" marked
* `review.csv`: everything a person must look at, each with the reasons, high-risk items first
* `ignored.csv`: newsletters, promotions and payment confirmations

## What it checks

| Check | Example |
| --- | --- |
| Mail type | invoice, credit note, payment reminder, vendor statement, remittance advice, or noise (List-Unsubscribe, promo wording) |
| Fields | invoice number, total due (not the subtotal or tax line), currency (INR, USD, EUR, GBP), invoice date, due date or `Net N` terms, PO number, GSTIN |
| Where it reads | plain and HTML bodies, `.txt`, `.csv` and `.html` attachments, PDF text (with `pypdf`). Other attachments are never opened or run |
| Vendor | sender domain must be in the vendor master; lookalike domains (`sharrnaoffice.in` for `sharmaoffice.in`, `c1oudnest.io`) and a known vendor name on an unknown domain are high risk |
| Payment fraud signs | requests to change bank details, Reply-To going to another domain, a GSTIN that differs from the vendor master, pressure to pay urgently |
| Duplicates | same vendor and invoice number in this batch or already in the ledger; same vendor, amount and date under a different number |
| Completeness | a missing number, amount or due date sends the invoice to review, along with any attachment that could not be read |

Every extracted value keeps the line it came from (`evidence`), so a reviewer can check it quickly.

## Optional LLM help

Rules handle most mail. For the rest you can pass any client with `complete(prompt) -> str`:

* unclear mail is labelled by the LLM, but only from the known labels;
* missing invoice fields are filled by the LLM **only if the value can be found in the email text**. An
  invented amount or date is dropped and the reason is recorded. A test covers this.

## Quick start

```bash
pip install -e ".[dev]"
python examples/make_examples.py      # 17 made-up emails, a vendor master and a ledger
apinbox run --mail examples/mail --vendors examples/vendors.csv --ledger examples/ledger.csv \
  --today 2026-12-18 -o out
```

Real output on the example mailbox:

```
17 emails: 4 invoices ready (INR 276710.00, USD 1240.00), 10 to review (2 high risk), 3 ignored
  READY   V02    CN-88213       USD     1,240.00  due 2026-12-20  due soon
  READY   V03    ML-77245       INR   132,160.00  due 2026-12-21  due soon
  READY   V01    SOS/2526/1187  INR    45,430.00  due 2027-01-01
  READY   V04    BC-2026-0412   INR    99,120.00  due 2027-01-04
  HIGH    V01                      invoice     possible impersonation: sender domain sharrnaoffice.in looks like sharmaoffice.in
  HIGH    V02                      invoice     Reply-To goes to a different domain (gmail.com)
  review  V01                      invoice     duplicate: same invoice already received in 01_sharma_invoice.eml
  review  V03                      credit_note credit note: apply against the original invoice, do not pay
  review  V05                      reminder    payment reminder for an invoice already in the ledger: check payment status
  review  V04                      statement   vendor statement: reconcile against the ledger
  review  accounts@zenithinteriors invoice     vendor not in the vendor master
  review  V05                      invoice     amount not found
  review  V05                      invoice     duplicate: this invoice number is already in the ledger
  review  V03                      noise       unclear mail from a known vendor: open and decide
```

The four genuine invoices (one from an HTML body, one from a text attachment, one from a PDF) go straight to
the queue. The fake "new bank details" mail from a lookalike domain asking for Rs 2,85,600 and the CloudNest
invoice whose replies go to a Gmail address are held as high risk.

## Inputs

* `vendors.csv`: `vendor_id,name,domains,gstin,terms_days` (`domains` separated by `|`)
* `ledger.csv` (optional): `vendor_id,invoice_no` for invoices already booked or paid

The example data is generated and fictional.

## Tests

`pytest -q` runs 10 tests: Indian and US invoice extraction (total vs subtotal and tax, lakh formatting, Net
terms), date formats, HTML, text and PDF attachments, the classifier on invoices, credit notes, reminders and
newsletters, lookalike and display-name spoofing, bank-change and Reply-To fraud flags, duplicates in the batch
and against the ledger, GSTIN mismatch, the LLM grounding rule, and the full example mailbox end to end.

## Limits

* Scanned PDFs without a text layer are sent to review as "needs OCR"; plug in OCR before this step if you get many.
* Excel invoices are not parsed yet.
* This finds risks for a person to confirm; it does not approve or make payments.

MIT licence.
