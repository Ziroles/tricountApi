"""Suggested assignments: learning who usually takes what."""

from __future__ import annotations

from app.suggestions import label_key, learn

MEMBERS = {"m-lea", "m-mathieu", "m-sam"}


def receipt(*lines: tuple[str, list[tuple[str, int]]]) -> dict:
    return {
        "lines": [
            {"label": label, "assignments": [{"memberUuid": u, "shares": s} for u, s in who]}
            for label, who in lines
        ]
    }


def test_case_accents_punctuation_and_split_units_do_not_count() -> None:
    assert label_key("Bière blonde 6PK") == label_key("BIERE-BLONDE 6 pk") == "biere blonde 6pk"
    assert label_key("") == label_key(None) == ""


def test_the_most_frequent_assignment_wins() -> None:
    history = [
        receipt(("LAIT", [("m-lea", 1)])),  # most recent
        receipt(("LAIT", [("m-lea", 1), ("m-mathieu", 1)])),
        receipt(("Lait", [("m-mathieu", 1), ("m-lea", 1)])),  # same, in another order
    ]
    learned = learn(history, MEMBERS)["lait"]
    assert learned.assignments == (("m-lea", 1), ("m-mathieu", 1))
    assert (learned.seen, learned.occurrences) == (2, 3)


def test_a_tie_goes_to_the_most_recent_habit() -> None:
    history = [receipt(("PAIN", [("m-sam", 1)])), receipt(("PAIN", [("m-lea", 1)]))]
    assert learn(history, MEMBERS)["pain"].assignments == (("m-sam", 1),)


def test_shares_are_kept() -> None:
    history = [receipt(("PIZZA", [("m-lea", 2), ("m-sam", 1)]))]
    assert learn(history, MEMBERS)["pizza"].assignments == (("m-lea", 2), ("m-sam", 1))


def test_dishes_left_to_everyone_and_former_members_teach_nothing() -> None:
    history = [
        receipt(("CAFE", []), ("THE", [("m-gone", 1)]), ("SUCRE", [("m-gone", 1), ("m-lea", 1)]))
    ]
    learned = learn(history, MEMBERS)
    assert "cafe" not in learned and "the" not in learned
    assert learned["sucre"].assignments == (("m-lea", 1),)


def test_a_dish_twice_on_one_receipt_counts_once() -> None:
    history = [receipt(("BIERE", [("m-sam", 1)]), ("BIERE", [("m-sam", 1)]))]
    assert learn(history, MEMBERS)["biere"].occurrences == 1
