"""Operator statistics: what is counted, and who may see it."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.stats import FORMER_MEMBER, group_stats

KEY = "k" * 40
MEMBERS = [{"uuid": "m-lea", "displayName": "Léa"}, {"uuid": "m-mathieu", "displayName": "Mathieu"}]


def _receipt(lines: list[dict[str, Any]], total: int = 0, merchant: str = "IGA") -> dict[str, Any]:
    return {
        "total_cents": total,
        "merchant": merchant,
        "purchase_date": "2026-11-03",
        "created_at": "2026-11-03T10:00:00+00:00",
        "document": {"lines": lines},
    }


def test_a_line_is_split_between_people_by_their_shares() -> None:
    line = {
        "label": "Bière blonde 6PK",
        "quantity": 3,
        "totalCents": 900,
        "assignments": [{"memberUuid": "m-lea", "shares": 2}, {"memberUuid": "m-mathieu", "shares": 1}],
    }
    stats = group_stats("Coloc", "CAD", MEMBERS, [_receipt([line], total=1035)])

    assert stats["people"] == [
        {"name": "Léa", "cents": 600, "items": 2.0, "lines": 1},
        {"name": "Mathieu", "cents": 300, "items": 1.0, "lines": 1},
    ]
    assert stats["totalCents"] == 1035
    assert stats["months"] == [{"month": "2026-11", "cents": 1035}]


def test_items_are_grouped_by_label_whatever_the_spelling() -> None:
    receipts = [
        _receipt([{"label": "BIERE BLONDE 6 PK", "quantity": 1, "totalCents": 300}]),
        _receipt([{"label": "Bière blonde 6PK", "quantity": 2, "totalCents": 600}]),
    ]
    stats = group_stats("Coloc", "CAD", MEMBERS, receipts)

    assert stats["topItems"] == [
        {"label": "BIERE BLONDE 6 PK", "quantity": 3, "cents": 900, "receipts": 2}
    ]
    assert stats["merchants"] == [{"name": "IGA", "receipts": 2, "cents": 0}]


def test_unassigned_lines_and_departed_members_are_still_counted() -> None:
    lines = [
        {"label": "Pain", "totalCents": 349},
        {"label": "Lait", "totalCents": 200, "assignments": [{"memberUuid": "m-gone", "shares": 1}]},
    ]
    stats = group_stats("Coloc", "CAD", MEMBERS, [_receipt(lines)])

    assert stats["unassignedCents"] == 349
    assert stats["people"] == [{"name": FORMER_MEMBER, "cents": 200, "items": 1.0, "lines": 1}]


def test_a_malformed_document_is_skipped_not_fatal() -> None:
    receipts = [
        {**_receipt([]), "document": ["not", "a", "dict"]},
        _receipt(["junk", {"label": None, "quantity": "x", "totalCents": float("inf"),
                           "assignments": [{"memberUuid": "m-lea", "shares": "two"}, "junk"]}]),
    ]
    stats = group_stats("Coloc", "CAD", [None, *MEMBERS], receipts)  # type: ignore[list-item]

    assert stats["receiptCount"] == 1
    assert stats["unassignedCents"] == 0
    assert stats["people"] == []


@pytest.fixture
def stats_key(env: Any, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(env.config, "STATS_KEY", KEY)
    monkeypatch.setattr(env.config, "STATS_ENABLED", True)
    return KEY


def test_without_a_key_the_page_does_not_exist(client: TestClient) -> None:
    assert client.get("/stats").status_code == 404
    assert client.get("/stats/app.js").status_code == 404
    assert client.get("/v1/stats", headers={"X-Stats-Key": ""}).status_code == 404


def test_the_stats_require_the_key(client: TestClient, stats_key: str) -> None:
    assert client.get("/v1/stats").status_code == 401
    assert client.get("/v1/stats", headers={"X-Stats-Key": "k" * 39}).status_code == 401
    # A device token opens the app, not the stats.
    assert client.get("/v1/stats", headers={"authorization": f"Bearer {stats_key}"}).status_code == 401


def test_the_stats_never_reveal_the_invitation_code(
    client: TestClient, device: dict[str, str], group: str, stats_key: str
) -> None:
    receipt = client.post(f"/v1/groups/{group}/receipts", headers=device).json()
    receipt["lines"] = [
        {"id": "l1", "label": "BREAD", "totalCents": 349,
         "assignments": [{"memberUuid": "m-lea", "shares": 1}]}
    ]
    assert client.put(f"/v1/receipts/{receipt['id']}", json=receipt, headers=device).status_code == 200

    response = client.get("/v1/stats", headers={"X-Stats-Key": stats_key})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert group not in response.text
    [stats] = response.json()["groups"]
    assert stats["people"] == [{"name": "Léa", "cents": 349, "items": 1.0, "lines": 1}]


def test_the_page_is_served_with_a_strict_policy(client: TestClient, stats_key: str) -> None:
    for path in ("/stats", "/stats/", "/stats/app.js", "/stats/app.css"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "script-src 'self'" in response.headers["content-security-policy"]
        assert response.headers["x-content-type-options"] == "nosniff"

    for path in ("/stats/index.html", "/stats/../main.py", "/stats/%2e%2e/config.py"):
        assert client.get(path).status_code == 404, path
