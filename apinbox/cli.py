"""apinbox run --mail DIR --vendors vendors.csv [--ledger paid.csv] [--today YYYY-MM-DD] -o out/"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path

from . import __version__
from .mail import read_folder
from .pipeline import load_ledger, process, summary
from .vendors import load_vendors


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        if rows:
            w = csv.DictWriter(fh, list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="apinbox", description="Accounts-payable mailbox to a checked invoice queue.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mail", required=True, help="folder of .eml files")
    r.add_argument("--vendors", required=True)
    r.add_argument("--ledger", help="CSV of invoices already booked (vendor_id,invoice_no)")
    r.add_argument("--today", help="YYYY-MM-DD, default today")
    r.add_argument("-o", "--out", default="out")
    a = p.parse_args(argv)

    today = date.fromisoformat(a.today) if a.today else date.today()
    items = process(read_folder(a.mail), load_vendors(a.vendors), today, load_ledger(a.ledger) if a.ledger else None)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ready = sorted((i for i in items if i.status == "ready"), key=lambda i: (i.due_date or date.max, i.vendor_id))
    review = sorted((i for i in items if i.status == "review"), key=lambda i: (i.severity != "high", i.received))
    write_csv(out / "ap_queue.csv", [i.row() for i in ready])
    write_csv(out / "review.csv", [i.row() for i in review])
    write_csv(out / "ignored.csv", [i.row() for i in items if i.status == "ignored"])
    s = summary(items)
    (out / "summary.json").write_text(json.dumps(s, indent=2), encoding="utf-8")
    print(f"{s['messages']} emails: {s['ready']} invoices ready ({', '.join(f'{k} {v}' for k, v in s['ready_totals'].items())}), "
          f"{s['review']} to review ({s['high_risk']} high risk), {s['ignored']} ignored")
    for i in ready:
        print(f"  READY   {i.vendor_id:<6} {i.invoice_no:<14} {i.currency} {i.amount:>12,.2f}  due {i.due_date}  {i.priority}")
    for i in review:
        tag = "HIGH  " if i.severity == "high" else "review"
        print(f"  {tag}  {(i.vendor_id or i.sender)[:24]:<24} {i.label:<11} {i.reasons[0]}")
    return 0
