"""
Suggested assignments: who usually takes what, in this group.

A group buys the same things week after week, and the same people take them:
the beer goes to one, the milk is shared by all. Retyping that on every receipt
is the slowest part of the job. We look at the group's previous receipts, find
the dishes that already appeared — by their label, normalised — and offer the
assignment they had most often.

Only a suggestion: the client prefills dishes nobody has taken yet, says so,
and the user corrects what changed. Nothing here writes a receipt.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

# Enough to cover a few months of weekly shopping, few enough to stay instant.
HISTORY_RECEIPTS = 60

_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
# "6 pk", "500 g", "2 l": a quantity and its short unit, printed apart or not.
_SPLIT_UNIT = re.compile(r"\b(\d+) ([a-z]{1,3})\b")


def label_key(label: str | None) -> str:
    """
    The label as a match key: case, accents and punctuation do not count.

    "Bière blonde 6PK", "BIERE BLONDE 6 PK" and "biere-blonde 6pk" are the same
    dish: tickets print "6PK" one week and "6 PK" the next.
    """
    if not label:
        return ""
    text = unicodedata.normalize("NFKD", label)
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    text = " ".join(_NOT_ALNUM.sub(" ", text).split())
    return _SPLIT_UNIT.sub(r"\1\2", text)


Signature = tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Suggestion:
    assignments: Signature
    # How many past receipts had this exact assignment for the dish…
    seen: int
    # …out of how many past receipts had the dish at all.
    occurrences: int


def _signature(assignments: Iterable[dict], members: set[str]) -> Signature:
    """An assignment as a comparable value; members who left the tricount drop out."""
    shares: dict[str, int] = {}
    for item in assignments or []:
        uuid = item.get("memberUuid")
        count = int(item.get("shares") or 0)
        if uuid in members and count > 0:
            shares[uuid] = shares.get(uuid, 0) + count
    return tuple(sorted(shares.items()))


def learn(history: Iterable[dict], members: set[str]) -> dict[str, Suggestion]:
    """
    Label key → the assignment it had most often.

    `history` is the group's receipts, most recent first. A tie goes to the most
    recent assignment: habits change, the latest one is the better guess. A dish
    left to everyone (no assignment) teaches nothing — it may just not have been
    handed out yet.
    """
    counts: dict[str, dict[Signature, int]] = {}
    first_seen: dict[str, dict[Signature, int]] = {}
    occurrences: dict[str, int] = {}

    for rank, document in enumerate(history):
        seen_here: set[str] = set()
        for line in document.get("lines") or []:
            key = label_key(line.get("label"))
            if not key:
                continue
            signature = _signature(line.get("assignments") or [], members)
            if not signature or key in seen_here:
                continue
            seen_here.add(key)
            occurrences[key] = occurrences.get(key, 0) + 1
            per_key = counts.setdefault(key, {})
            per_key[signature] = per_key.get(signature, 0) + 1
            first_seen.setdefault(key, {}).setdefault(signature, rank)

    learned: dict[str, Suggestion] = {}
    for key, per_key in counts.items():
        best = min(per_key, key=lambda sig: (-per_key[sig], first_seen[key][sig]))
        learned[key] = Suggestion(best, per_key[best], occurrences[key])
    return learned
