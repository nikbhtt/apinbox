"""Vendor master lookup and sender checks: known domains, lookalike domains, Reply-To redirection."""
from __future__ import annotations

import csv
from dataclasses import dataclass

CONFUSABLE = str.maketrans({"0": "o", "1": "l", "i": "l", "5": "s", "3": "e", "4": "a", "7": "t"})


@dataclass(frozen=True)
class Vendor:
    id: str
    name: str
    domains: tuple[str, ...]
    gstin: str = ""
    terms_days: int | None = None


def load_vendors(path) -> list[Vendor]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            out.append(Vendor(r["vendor_id"].strip(), r["name"].strip(),
                              tuple(d.strip().lower() for d in r["domains"].split("|") if d.strip()),
                              (r.get("gstin") or "").strip().upper(),
                              int(r["terms_days"]) if (r.get("terms_days") or "").strip() else None))
    return out


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _skeleton(domain: str) -> str:
    return domain.replace("rn", "m").replace("vv", "w").translate(CONFUSABLE).replace("-", "")


@dataclass
class Match:
    vendor: Vendor | None
    how: str  # "domain", "lookalike", "name", "none"
    detail: str = ""


def match_vendor(vendors: list[Vendor], domain: str, display_name: str = "") -> Match:
    for v in vendors:
        if domain in v.domains:
            return Match(v, "domain")
    for v in vendors:
        for d in v.domains:
            if _skeleton(domain) == _skeleton(d) or (len(d) > 6 and _edit_distance(domain, d) <= 2):
                return Match(v, "lookalike", f"sender domain {domain} looks like {d}")
    dn = display_name.lower()
    for v in vendors:
        if dn and (v.name.lower() in dn or dn in v.name.lower()):
            return Match(v, "name", f"display name matches {v.name} but domain {domain} is not on file")
    return Match(None, "none")
