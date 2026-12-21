"""
Route tests.

Three properties deserve to be held by tests rather than by vigilance: **scope**
(a device never sees another one's group), **concurrency** (two simultaneous
edits do not overwrite each other silently), and **secrecy** (a saved Gemini key
never comes back out in full).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from .conftest import CREDENTIALS


# ── Identity ──────────────────────────────────────────────────────────────────


def test_a_device_enrols_without_asking_for_anything(client: TestClient) -> None:
    response = client.post("/v1/devices")
    assert response.status_code == 201
    assert response.json()["token"]


def test_nothing_is_reachable_without_a_token(client: TestClient) -> None:
    assert client.get("/v1/groups").status_code == 401
    assert client.get("/v1/me").status_code == 401


def test_a_made_up_token_is_refused(client: TestClient) -> None:
    response = client.get("/v1/me", headers={"authorization": "Bearer anything"})
    assert response.status_code == 401


def test_the_instance_key_closes_enrolment(env: Any, monkeypatch: Any) -> None:
    import importlib

    monkeypatch.setenv("SPLITTICKET_SIGNUP_KEY", "x" * 32)
    from app import auth, config

    importlib.reload(config)
    importlib.reload(auth)
    from app.routes import identity

    importlib.reload(identity)
    from app import main

    importlib.reload(main)

    with TestClient(main.app) as client:
        assert client.post("/v1/devices").status_code == 401
        assert client.post("/v1/devices", headers={"x-signup-key": "x" * 32}).status_code == 201


# ── Gemini key ────────────────────────────────────────────────────────────────


BLOB = "v1.ZmFrZS1pdg==.Y2lwaGVydGV4dC10aGUtc2VydmVyLWNhbm5vdC1yZWFk"


def test_the_blob_comes_back_exactly_as_it_was_stored(
    client: TestClient, account: dict[str, str]
) -> None:
    client.put("/v1/me/settings", json={"geminiKeyBlob": BLOB}, headers=account)
    settings = client.get("/v1/me", headers=account).json()["settings"]

    # Verbatim: the server is a shelf, not a reader. It cannot parse this, and
    # handing it back unchanged is the whole of its job.
    assert settings["geminiKeyBlob"] == BLOB


def test_storing_a_key_needs_an_account(client: TestClient, device: dict[str, str]) -> None:
    """
    No account means no password, and no password means nothing to derive a
    decryption key from. Storing a blob nobody could ever open is worse than
    refusing it.
    """
    response = client.put("/v1/me/settings", json={"geminiKeyBlob": BLOB}, headers=device)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "account_required"


def test_updating_the_model_does_not_clear_the_blob(
    client: TestClient, account: dict[str, str]
) -> None:
    client.put("/v1/me/settings", json={"geminiKeyBlob": BLOB}, headers=account)
    client.put("/v1/me/settings", json={"geminiModel": "gemini-3-flash"}, headers=account)

    settings = client.get("/v1/me", headers=account).json()["settings"]
    assert settings["geminiKeyBlob"] == BLOB
    assert settings["geminiModel"] == "gemini-3-flash"


def test_an_empty_string_clears_the_blob(client: TestClient, account: dict[str, str]) -> None:
    client.put("/v1/me/settings", json={"geminiKeyBlob": BLOB}, headers=account)
    client.put("/v1/me/settings", json={"geminiKeyBlob": ""}, headers=account)
    assert client.get("/v1/me", headers=account).json()["settings"]["geminiKeyBlob"] is None


def test_no_route_accepts_a_plaintext_gemini_key(
    client: TestClient, account: dict[str, str], env: Any
) -> None:
    """
    The old contract took the key in the clear and encrypted it here. Sending it
    that way must now be ignored outright — not stored, not encrypted, not
    written anywhere.
    """
    client.put("/v1/me/settings", json={"geminiApiKey": "AIzaSyTOPSECRET12345"}, headers=account)
    from app import config

    assert client.get("/v1/me", headers=account).json()["settings"]["geminiKeyBlob"] is None
    assert b"AIzaSyTOPSECRET12345" not in config.DB_PATH.read_bytes()


# ── Groups ────────────────────────────────────────────────────────────────────


def test_joining_a_group_brings_back_the_tricount_members(
    client: TestClient, device: dict[str, str]
) -> None:
    response = client.post(
        "/v1/groups", json={"shareUrl": "https://tricount.com/tABC123456"}, headers=device
    )
    body = response.json()

    assert response.status_code == 201
    assert body["id"] == "tABC123456"
    assert body["title"] == "Flatshare"
    # Members deleted from the tricount are not offered for assignment.
    assert [member["displayName"] for member in body["members"]] == ["Léa", "Mathieu"]


def test_the_bare_code_works_as_well_as_the_link(
    client: TestClient, device: dict[str, str]
) -> None:
    assert client.post("/v1/groups", json={"shareUrl": "tABC123456"}, headers=device).status_code == 201


def test_something_that_is_not_a_link_is_refused(
    client: TestClient, device: dict[str, str]
) -> None:
    response = client.post("/v1/groups", json={"shareUrl": "hello there!"}, headers=device)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_share_url"


def test_joining_twice_does_not_duplicate(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    client.post("/v1/groups", json={"shareUrl": "tABC123456"}, headers=device)
    assert len(client.get("/v1/groups", headers=device).json()) == 1


def test_a_device_does_not_see_another_ones_group(
    client: TestClient, group: str, other_device: dict[str, str]
) -> None:
    assert client.get("/v1/groups", headers=other_device).json() == []
    # 404 and not 403: having no access and not existing are indistinguishable.
    assert client.get(f"/v1/groups/{group}", headers=other_device).status_code == 404


def test_leaving_a_group_only_removes_it_for_yourself(
    client: TestClient, device: dict[str, str], other_device: dict[str, str], group: str
) -> None:
    client.post("/v1/groups", json={"shareUrl": group}, headers=other_device)
    assert client.delete(f"/v1/groups/{group}", headers=device).status_code == 204

    assert client.get("/v1/groups", headers=device).json() == []
    assert len(client.get("/v1/groups", headers=other_device).json()) == 1


# ── Receipts ──────────────────────────────────────────────────────────────────


def _new_receipt(client: TestClient, headers: dict[str, str], group: str) -> dict[str, Any]:
    response = client.post(f"/v1/groups/{group}/receipts", headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_receipt_is_born_empty_and_in_draft(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    assert receipt["status"] == "draft"
    assert receipt["version"] == 1
    assert receipt["lines"] == []


def test_writing_a_receipt_increments_its_version(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    receipt["merchant"] = "IGA"
    receipt["lines"] = [
        {"id": "l1", "label": "BREAD", "quantity": 1, "unitPriceCents": 349, "totalCents": 349}
    ]

    response = client.put(f"/v1/receipts/{receipt['id']}", json=receipt, headers=device)
    updated = response.json()

    assert response.status_code == 200
    assert updated["version"] == 2
    assert updated["merchant"] == "IGA"
    assert updated["lines"][0]["totalCents"] == 349


def test_two_simultaneous_edits_do_not_overwrite_each_other(
    client: TestClient, device: dict[str, str], other_device: dict[str, str], group: str
) -> None:
    client.post("/v1/groups", json={"shareUrl": group}, headers=other_device)
    receipt = _new_receipt(client, device, group)

    # Both devices start from the same version.
    first, second = dict(receipt), dict(receipt)
    first["merchant"] = "Written first"
    second["merchant"] = "Written second"

    assert client.put(f"/v1/receipts/{receipt['id']}", json=first, headers=device).status_code == 200

    conflict = client.put(f"/v1/receipts/{receipt['id']}", json=second, headers=other_device)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "version_conflict"
    # The current receipt comes with the refusal: the client can explain and resume.
    assert conflict.json()["detail"]["current"]["merchant"] == "Written first"


def test_the_receipt_total_follows_lines_taxes_and_adjustments(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    receipt["lines"] = [
        {"id": "l1", "label": "A", "quantity": 1, "unitPriceCents": 1000, "totalCents": 1000}
    ]
    receipt["taxes"] = [{"id": "t1", "label": "TPS", "code": "TPS", "amountCents": 50}]
    receipt["adjustments"] = [
        {"id": "a1", "label": "Discount", "amountCents": -100, "mode": "proportional"}
    ]
    client.put(f"/v1/receipts/{receipt['id']}", json=receipt, headers=device)

    summary = client.get(f"/v1/groups/{group}/receipts", headers=device).json()[0]
    # The tip is not part of this total: it does not appear on the receipt.
    assert summary["totalCents"] == 950


def test_a_discount_on_some_dishes_keeps_its_dishes_and_its_split(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    receipt["lines"] = [
        {"id": "l1", "label": "A", "quantity": 1, "unitPriceCents": 1000, "totalCents": 1000},
        {"id": "l2", "label": "B", "quantity": 1, "unitPriceCents": 500, "totalCents": 500},
    ]
    receipt["adjustments"] = [
        {
            "id": "a1",
            "label": "Remise",
            "amountCents": -300,
            "mode": "lines",
            "lineIds": ["l1"],
            "split": "equal",
        },
        # Written by an older client: the new fields take their defaults.
        {"id": "a2", "label": "Écart", "amountCents": -10, "mode": "proportional"},
    ]
    response = client.put(f"/v1/receipts/{receipt['id']}", json=receipt, headers=device)
    assert response.status_code == 200, response.text

    stored = client.get(f"/v1/receipts/{receipt['id']}", headers=device).json()
    first, second = stored["adjustments"]
    assert (first["mode"], first["lineIds"], first["split"]) == ("lines", ["l1"], "equal")
    assert (second["lineIds"], second["split"]) == ([], "prorata")


def test_an_unknown_discount_split_is_refused(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    receipt["adjustments"] = [
        {"id": "a1", "label": "Remise", "amountCents": -300, "mode": "lines", "split": "half"}
    ]
    response = client.put(f"/v1/receipts/{receipt['id']}", json=receipt, headers=device)
    assert response.status_code == 422


def test_suggestions_come_from_the_groups_previous_receipts(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    def line(line_id: str, label: str, who: list[str]) -> dict[str, Any]:
        return {
            "id": line_id,
            "label": label,
            "totalCents": 500,
            "assignments": [{"memberUuid": uuid, "shares": 1} for uuid in who],
        }

    past = _new_receipt(client, device, group)
    past["lines"] = [line("p1", "BIÈRE 6PK", ["m-mathieu"]), line("p2", "LAIT", [])]
    client.put(f"/v1/receipts/{past['id']}", json=past, headers=device)

    current = _new_receipt(client, device, group)
    current["lines"] = [
        line("c1", "Biere 6 pk", []),
        line("c2", "LAIT", []),  # never handed out: nothing to learn
        line("c3", "BIERE 6PK", ["m-lea"]),  # already taken: left alone
    ]
    client.put(f"/v1/receipts/{current['id']}", json=current, headers=device)

    response = client.get(f"/v1/receipts/{current['id']}/suggestions", headers=device)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["receiptCount"] == 1
    assert body["lines"] == [
        {
            "lineId": "c1",
            "assignments": [{"memberUuid": "m-mathieu", "shares": 1}],
            "seen": 1,
            "occurrences": 1,
        }
    ]


def test_suggestions_stay_inside_the_group(
    client: TestClient, device: dict[str, str], other_device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.get(f"/v1/receipts/{receipt['id']}/suggestions", headers=other_device)
    assert response.status_code == 404


def test_a_receipt_keeps_what_was_suggested(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    receipt["suggestedAt"] = "2026-11-03T10:00:00Z"
    receipt["suggestedLineIds"] = ["l1"]
    client.put(f"/v1/receipts/{receipt['id']}", json=receipt, headers=device)

    stored = client.get(f"/v1/receipts/{receipt['id']}", headers=device).json()
    assert stored["suggestedAt"] == "2026-11-03T10:00:00Z"
    assert stored["suggestedLineIds"] == ["l1"]


def test_a_receipt_is_shared_by_the_whole_group(
    client: TestClient, device: dict[str, str], other_device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    client.post("/v1/groups", json={"shareUrl": group}, headers=other_device)

    assert client.get(f"/v1/receipts/{receipt['id']}", headers=other_device).status_code == 200


def test_a_receipt_stays_invisible_outside_the_group(
    client: TestClient, device: dict[str, str], other_device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    assert client.get(f"/v1/receipts/{receipt['id']}", headers=other_device).status_code == 404


def test_deleting_a_receipt_takes_its_photo_with_it(
    client: TestClient, device: dict[str, str], group: str, env: Any
) -> None:
    from app import config

    receipt = _new_receipt(client, device, group)
    client.post(
        f"/v1/receipts/{receipt['id']}/image",
        files={"file": ("receipt.jpg", b"\xff\xd8\xff-photo", "image/jpeg")},
        headers=device,
    )
    assert len(list(config.IMAGES_DIR.iterdir())) == 1

    client.delete(f"/v1/receipts/{receipt['id']}", headers=device)
    assert list(config.IMAGES_DIR.iterdir()) == []


def test_a_replaced_photo_does_not_leave_the_old_one_behind(
    client: TestClient, device: dict[str, str], group: str, env: Any
) -> None:
    from app import config

    receipt = _new_receipt(client, device, group)
    for _ in range(3):
        client.post(
            f"/v1/receipts/{receipt['id']}/image",
            files={"file": ("t.jpg", b"photo", "image/jpeg")},
            headers=device,
        )
    assert len(list(config.IMAGES_DIR.iterdir())) == 1


def test_an_unsupported_image_format_is_refused(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.post(
        f"/v1/receipts/{receipt['id']}/image",
        files={"file": ("receipt.pdf", b"%PDF-1.4", "application/pdf")},
        headers=device,
    )
    assert response.status_code == 415


def test_a_reading_done_by_the_browser_is_sanitised_like_any_other(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    """
    The user called Gemini themselves, with a key this server never saw. What
    comes back is raw model output — untrusted, exactly as it was when we made
    the call ourselves — so it goes through the same normalisation.
    """
    receipt = _new_receipt(client, device, group)
    raw = """```json
    {"merchant": "Chez Bob",
     "lines": [{"label": "Poutine", "quantity": 2, "unitPrice": "9.50", "total": "19.00"}],
     "taxes": [{"label": "TPS", "rate": "5", "amount": "0.95"}]}
    ```"""

    response = client.post(
        f"/v1/receipts/{receipt['id']}/extraction", json={"rawText": raw}, headers=device
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["merchant"] == "Chez Bob"
    assert body["step"] == "verify"
    # Amounts arrive as text and leave as cents: the Markdown fence, the string
    # prices and the missing ids are all handled on this side.
    assert [(l["label"], l["quantity"], l["totalCents"]) for l in body["lines"]] == [
        ("Poutine", 2, 1900)
    ]
    assert body["taxes"][0]["amountCents"] == 95
    assert body["lines"][0]["id"]


def test_unusable_model_output_is_refused_rather_than_written(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.post(
        f"/v1/receipts/{receipt['id']}/extraction",
        json={"rawText": "I'm sorry, I cannot read this receipt."},
        headers=device,
    )
    assert response.status_code == 400
    assert client.get(f"/v1/receipts/{receipt['id']}", headers=device).json()["lines"] == []


def test_scanning_without_a_photo_says_so_clearly(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.post(f"/v1/receipts/{receipt['id']}/scan", headers=device)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "image_missing"


def test_without_any_gemini_key_the_message_invites_setting_one(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    receipt = _new_receipt(client, device, group)
    client.post(
        f"/v1/receipts/{receipt['id']}/image",
        files={"file": ("t.jpg", b"photo", "image/jpeg")},
        headers=device,
    )
    response = client.post(f"/v1/receipts/{receipt['id']}/scan", headers=device)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "no_gemini_key"
    assert "settings" in response.json()["detail"]["reason"]


# ── Pushing to Tricount ───────────────────────────────────────────────────────


def test_the_push_assigns_shares_by_member_uuid(
    client: TestClient, device: dict[str, str], group: str, tricount: Any
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.post(
        f"/v1/receipts/{receipt['id']}/push",
        json={
            "description": "IGA — 14/03/2026",
            "totalCents": 3000,
            "payerMemberUuid": "m-lea",
            "shares": [
                {"memberUuid": "m-lea", "amountCents": 2000},
                {"memberUuid": "m-mathieu", "amountCents": 1000},
            ],
            "date": "2026-03-14",
        },
        headers=device,
    )

    assert response.status_code == 200
    assert response.json()["transactionId"] == "987654"

    sent = tricount.created[-1]
    assert sent["payer"].uuid == "m-lea"
    assert [(member.uuid, amount) for member, amount in sent["allocations"]] == [
        ("m-lea", 20.0),
        ("m-mathieu", 10.0),
    ]


def test_a_split_that_does_not_add_up_is_not_sent(
    client: TestClient, device: dict[str, str], group: str, tricount: Any
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.post(
        f"/v1/receipts/{receipt['id']}/push",
        json={
            "totalCents": 3000,
            "payerMemberUuid": "m-lea",
            # One cent is missing: better to send nothing.
            "shares": [
                {"memberUuid": "m-lea", "amountCents": 2000},
                {"memberUuid": "m-mathieu", "amountCents": 999},
            ],
        },
        headers=device,
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "split_mismatch"
    assert tricount.created == []


def test_a_member_gone_from_the_tricount_stops_the_push(
    client: TestClient, device: dict[str, str], group: str, tricount: Any
) -> None:
    receipt = _new_receipt(client, device, group)
    response = client.post(
        f"/v1/receipts/{receipt['id']}/push",
        json={
            "totalCents": 1000,
            "payerMemberUuid": "m-lea",
            "shares": [{"memberUuid": "m-ghost", "amountCents": 1000}],
        },
        headers=device,
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "member_gone"
    assert tricount.created == []


def test_a_rejected_tricount_login_fails_the_push_cleanly(
    client: TestClient,
    device: dict[str, str],
    group: str,
    tricount: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def rejected_login() -> None:
        raise RuntimeError("422 Client Error: Unprocessable Entity")

    monkeypatch.setattr(tricount, "get_client", rejected_login)
    receipt = _new_receipt(client, device, group)
    response = client.post(
        f"/v1/receipts/{receipt['id']}/push",
        json={
            "totalCents": 1000,
            "payerMemberUuid": "m-lea",
            "shares": [{"memberUuid": "m-lea", "amountCents": 1000}],
        },
        headers=device,
    )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "tricount_failed"


# ── Optional accounts ─────────────────────────────────────────────────────────


def test_an_account_finds_its_groups_again_from_another_device(
    client: TestClient, device: dict[str, str], other_device: dict[str, str], group: str
) -> None:
    assert client.post("/v1/accounts", json=CREDENTIALS, headers=device).status_code == 201

    # The group joined before the account was created must have followed.
    assert [g["id"] for g in client.get("/v1/groups", headers=device).json()] == [group]

    login = {"email": CREDENTIALS["email"], "proof": CREDENTIALS["proof"]}
    assert client.post("/v1/sessions", json=login, headers=other_device).status_code == 200
    assert [g["id"] for g in client.get("/v1/groups", headers=other_device).json()] == [group]


def test_a_blob_saved_on_one_device_is_readable_on_the_next(
    client: TestClient, device: dict[str, str], other_device: dict[str, str]
) -> None:
    """
    The point of the whole arrangement: the key follows the account, while the
    server holds only something it cannot open.
    """
    client.post("/v1/accounts", json=CREDENTIALS, headers=device)
    client.put("/v1/me/settings", json={"geminiKeyBlob": BLOB}, headers=device)

    login = {"email": CREDENTIALS["email"], "proof": CREDENTIALS["proof"]}
    client.post("/v1/sessions", json=login, headers=other_device)

    assert client.get("/v1/me", headers=other_device).json()["settings"]["geminiKeyBlob"] == BLOB


def test_a_wrong_proof_attaches_nothing(
    client: TestClient, device: dict[str, str], other_device: dict[str, str]
) -> None:
    client.post("/v1/accounts", json=CREDENTIALS, headers=device)
    response = client.post(
        "/v1/sessions",
        json={"email": CREDENTIALS["email"], "proof": "n" * 44},
        headers=other_device,
    )
    assert response.status_code == 401


def test_an_address_already_taken_is_refused(
    client: TestClient, device: dict[str, str], other_device: dict[str, str]
) -> None:
    client.post("/v1/accounts", json=CREDENTIALS, headers=device)
    assert client.post("/v1/accounts", json=CREDENTIALS, headers=other_device).status_code == 409


def test_the_salt_of_an_account_is_the_one_it_was_created_with(
    client: TestClient, device: dict[str, str]
) -> None:
    client.post("/v1/accounts", json=CREDENTIALS, headers=device)
    response = client.post(
        "/v1/accounts/salt", json={"email": CREDENTIALS["email"]}, headers=device
    )
    assert response.json()["kdfSalt"] == CREDENTIALS["kdfSalt"]


def test_an_unknown_address_gets_a_stable_decoy_salt(
    client: TestClient, device: dict[str, str]
) -> None:
    """
    A 404 here would answer "does this person have an account?" to anyone who
    asks. The decoy has to look like a salt, and has to be the same one twice —
    a real salt does not change between two attempts either.
    """
    ask = lambda: client.post(  # noqa: E731
        "/v1/accounts/salt", json={"email": "nobody@example.com"}, headers=device
    ).json()["kdfSalt"]

    first = ask()
    assert first != "" and first == ask()


def test_health_announces_what_the_instance_can_do(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["ok"] is True
    assert body["serverHasGeminiKey"] is False


def test_an_unknown_code_talks_about_the_link_not_the_service(
    client: TestClient, device: dict[str, str]
) -> None:
    """`tUNKNOWN` has the shape of a code but leads nowhere. The message must send
    the user to check their link, not make them retry endlessly."""
    response = client.post("/v1/groups", json={"shareUrl": "tUNKNOWN"}, headers=device)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "group_not_found"
    assert "link" in response.json()["detail"]["reason"]


# ── Housekeeping ──────────────────────────────────────────────────────────────


def test_the_purge_deletes_the_photo_but_keeps_the_receipt(
    client: TestClient, device: dict[str, str], group: str, env: Any
) -> None:
    from app import config, db, maintenance

    receipt = _new_receipt(client, device, group)
    client.post(
        f"/v1/receipts/{receipt['id']}/image",
        files={"file": ("t.jpg", b"photo", "image/jpeg")},
        headers=device,
    )
    # Age the photo by six months.
    db.execute("UPDATE image SET created_at = '2020-01-01T00:00:00+00:00'")

    assert maintenance.purge_old_images(days=90) == 1

    assert list(config.IMAGES_DIR.iterdir()) == []
    # The receipt survives, and knows it has no photo any more.
    body = client.get(f"/v1/receipts/{receipt['id']}", headers=device).json()
    assert body["imageId"] is None
    assert client.get(f"/v1/receipts/{receipt['id']}/image", headers=device).status_code == 404


def test_the_purge_spares_recent_photos(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    from app import maintenance

    receipt = _new_receipt(client, device, group)
    client.post(
        f"/v1/receipts/{receipt['id']}/image",
        files={"file": ("t.jpg", b"photo", "image/jpeg")},
        headers=device,
    )
    assert maintenance.purge_old_images(days=90) == 0
    assert client.get(f"/v1/receipts/{receipt['id']}", headers=device).json()["imageId"] is not None


def test_a_zero_retention_disables_the_purge(
    client: TestClient, device: dict[str, str], group: str
) -> None:
    """Never purging is a hosting choice, not a value to correct."""
    from app import db, maintenance

    receipt = _new_receipt(client, device, group)
    client.post(
        f"/v1/receipts/{receipt['id']}/image",
        files={"file": ("t.jpg", b"photo", "image/jpeg")},
        headers=device,
    )
    db.execute("UPDATE image SET created_at = '2020-01-01T00:00:00+00:00'")

    assert maintenance.purge_old_images(days=0) == 0
    assert client.get(f"/v1/receipts/{receipt['id']}", headers=device).json()["imageId"] is not None


def test_the_purge_collects_orphan_files(
    client: TestClient, device: dict[str, str], group: str, env: Any
) -> None:
    """An upload cut off between the file and the database leaves a file nothing names."""
    from app import config, maintenance

    config.ensure_directories()
    (config.IMAGES_DIR / "orphan.bin").write_bytes(b"lost")

    assert maintenance.purge_orphan_files() == 1
    assert list(config.IMAGES_DIR.iterdir()) == []


def test_health_announces_the_contract_version(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["contractVersion"] == "1"
    assert body["imageRetentionDays"] == 90
