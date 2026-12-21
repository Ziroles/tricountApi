"""
Instance statistics: who consumed what, what gets bought the most, where, when.

Read-only, over every group of the instance. Reserved to the operator: the page
is only served when SPLITTICKET_STATS_KEY is set (see `routes/stats.py`).

What is counted, so the figures can be read without surprise:
 - a person's consumption is the sum of the lines assigned to them, split by
   their shares, **before** taxes, tip and discounts — those are spread at
   settlement time and do not belong to any article;
 - a line nobody was assigned to counts as "unassigned";
 - spending per merchant and per month uses the receipt total, taxes included.

The group id is never returned: it is the Tricount invitation code, and anyone
holding it can open the tricount.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .suggestions import label_key

TOP_ITEMS = 15
TOP_MERCHANTS = 10
TOP_RECEIPTS = 10
MONTHS = 12

_MONTH = re.compile(r"^\d{4}-\d{2}")
FORMER_MEMBER = "Former member"


def group_stats(
    title: str, currency: str, members: list[dict[str, Any]], receipts: Iterable[dict[str, Any]]
) -> dict[str, Any]:
    """
    Statistics of one group.

    `receipts` yields {"id", "total_cents", "merchant", "purchase_date",
    "created_at", "document"} — the document already parsed — most recent first.
    """
    names = {
        str(member.get("uuid")): str(member.get("displayName") or "?")
        for member in members
        if isinstance(member, dict)
    }
    people: dict[str, dict[str, float]] = {}
    items: dict[str, dict[str, Any]] = {}
    merchants: dict[str, dict[str, Any]] = {}
    months: dict[str, int] = {}
    biggest: list[dict[str, Any]] = []
    receipt_count = line_count = total_cents = unassigned_cents = 0
    first: str | None = None
    last: str | None = None

    for receipt in receipts:
        document = receipt["document"] if isinstance(receipt["document"], dict) else {}
        lines = [line for line in document.get("lines") or [] if isinstance(line, dict)]
        if not lines:
            continue
        receipt_count += 1
        receipt_total = int(receipt.get("total_cents") or 0)
        total_cents += receipt_total
        # The biggest receipts are listed so a misread one can be found and deleted.
        biggest.append(
            {
                "id": receipt.get("id"),
                "merchant": receipt.get("merchant"),
                "date": str(receipt.get("purchase_date") or receipt.get("created_at") or "")[:10] or None,
                "totalCents": receipt_total,
                "lineCount": len(lines),
            }
        )
        biggest = sorted(biggest, key=lambda item: -abs(item["totalCents"]))[:TOP_RECEIPTS]

        day = str(receipt.get("purchase_date") or receipt.get("created_at") or "")
        if _MONTH.match(day):
            months[day[:7]] = months.get(day[:7], 0) + receipt_total
            first = day[:10] if first is None or day[:10] < first else first
            last = day[:10] if last is None or day[:10] > last else last

        merchant = str(receipt.get("merchant") or "").strip()
        if merchant:
            entry = merchants.setdefault(label_key(merchant), {"name": merchant, "receipts": 0, "cents": 0})
            entry["receipts"] += 1
            entry["cents"] += receipt_total

        for line in lines:
            line_count += 1
            cents = _int(line.get("totalCents"))
            quantity = max(_int(line.get("quantity")), 1)

            key = label_key(line.get("label"))
            if key and cents > 0:
                # Receipts are most recent first: the label kept is the latest spelling.
                item = items.setdefault(
                    key, {"label": str(line.get("label")).strip(), "quantity": 0, "cents": 0, "receipts": 0}
                )
                item["quantity"] += quantity
                item["cents"] += cents
                item["receipts"] += 1

            shares = {}
            for assignment in line.get("assignments") or []:
                if isinstance(assignment, dict) and _int(assignment.get("shares")) > 0:
                    uuid = str(assignment.get("memberUuid"))
                    shares[uuid] = shares.get(uuid, 0) + _int(assignment.get("shares"))
            total_shares = sum(shares.values())
            if total_shares == 0:
                unassigned_cents += cents
                continue
            for uuid, count in shares.items():
                person = people.setdefault(uuid, {"cents": 0.0, "items": 0.0, "lines": 0})
                person["cents"] += cents * count / total_shares
                person["items"] += quantity * count / total_shares
                person["lines"] += 1

    return {
        "title": title,
        "currency": currency,
        "receiptCount": receipt_count,
        "lineCount": line_count,
        "totalCents": total_cents,
        "unassignedCents": unassigned_cents,
        "firstPurchase": first,
        "lastPurchase": last,
        "people": sorted(
            (
                {
                    "name": names.get(uuid, FORMER_MEMBER),
                    "cents": round(person["cents"]),
                    "items": round(person["items"], 1),
                    "lines": int(person["lines"]),
                }
                for uuid, person in people.items()
            ),
            key=lambda person: -person["cents"],
        ),
        "topItems": sorted(items.values(), key=lambda item: (-item["quantity"], -item["cents"]))[
            :TOP_ITEMS
        ],
        "merchants": sorted(merchants.values(), key=lambda merchant: -merchant["cents"])[
            :TOP_MERCHANTS
        ],
        "biggestReceipts": biggest,
        "months": [{"month": month, "cents": months[month]} for month in sorted(months)[-MONTHS:]],
    }


def _int(value: Any) -> int:
    """Documents come from the client: a malformed number counts as zero, never as a crash."""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
