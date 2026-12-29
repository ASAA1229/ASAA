"""Credit notes, invoice void, ageing buckets and statements. All data is TEMPORARY / TEST DATA. The invoice total is 110.00 USD, due 2026-11-30."""
import pytest

from tests.test_ar_adjustments import as_user, issued_invoice, outstanding

URL = "/api/v1/ar"


def credit(client, invoice_id, amount, reason="Service shortfall"):
    return client.post(f"{URL}/credit-notes", json={"invoice_id": invoice_id, "amount": amount, "reason": reason})


def review(client, note_id, decision="approve"):
    return client.post(f"{URL}/credit-notes/{note_id}/review", json={"decision": decision, "reason": "checked"})


def test_credit_note_needs_an_independent_approver_and_then_reduces_the_balance(client):
    customer, inv = issued_invoice(client)
    note = credit(client, inv["id"], "30.00").json()
    assert note["status"] == "Pending Approval" and float(outstanding(client, inv["id"])) == 110
    assert review(client, note["id"]).status_code == 403
    as_user(client, "checker")
    assert review(client, note["id"]).json()["status"] == "Approved"
    assert review(client, note["id"]).json()["detail"]["code"] == "credit_note_not_pending"
    assert float(outstanding(client, inv["id"])) == 80
    statement = client.get(f"{URL}/customers/{customer['id']}/statement").json()
    assert [(e["type"], e["running_balance"]) for e in statement["entries"]] == [("invoice", "110.00"), ("credit_note", "80.00")]


def test_rejected_credit_leaves_the_balance_and_frees_the_reserved_amount(client):
    _, inv = issued_invoice(client)
    note = credit(client, inv["id"], "110.00").json()
    blocked = credit(client, inv["id"], "0.01")
    assert blocked.status_code == 409 and blocked.json()["detail"]["pending_credit_amount"] == "110.00"
    as_user(client, "checker")
    assert review(client, note["id"], "reject").json()["status"] == "Rejected"
    assert float(outstanding(client, inv["id"])) == 110
    assert credit(client, inv["id"], "0.01").status_code == 201


@pytest.mark.parametrize("amount,status", [("110.00", 201), ("110.01", 409), ("0", 422), ("-5", 422), ("1.001", 422), ("abc", 422)])
def test_credit_amount_boundaries(client, amount, status):
    _, inv = issued_invoice(client)
    assert credit(client, inv["id"], amount).status_code == status


def test_a_fully_credited_invoice_is_closed(client):
    _, inv = issued_invoice(client)
    note = credit(client, inv["id"], "110.00").json()
    as_user(client, "checker")
    review(client, note["id"])
    assert client.get(f"{URL}/invoices/{inv['id']}").json()["status"] == "Credited"
    assert credit(client, inv["id"], "1.00").json()["detail"]["code"] == "invoice_not_creditable"
    assert client.get(f"{URL}/aging", params={"as_of": "2026-12-15"}).json()["by_currency"] == {}


def test_a_receipt_recorded_after_the_request_can_block_approval(client):
    customer, inv = issued_invoice(client)
    note = credit(client, inv["id"], "60.00").json()
    r = client.post(f"{URL}/receipts", json={"customer_id": customer["id"], "currency": "USD", "amount": "60.00", "received_date": "2026-11-05", "reference": "R-9",
                                             "allocations": [{"invoice_id": inv["id"], "amount": "60.00"}]})
    assert r.status_code == 201, r.text
    as_user(client, "checker")
    blocked = review(client, note["id"])
    assert blocked.status_code == 409 and blocked.json()["detail"]["outstanding_amount"] == "50.00"
    assert client.get(f"{URL}/credit-notes", params={"status": "Pending Approval"}).json()[0]["id"] == note["id"]


def test_void_only_untouched_issued_invoices(client):
    _, inv = issued_invoice(client)
    note = credit(client, inv["id"], "10.00").json()
    void = lambda: client.post(f"{URL}/invoices/{inv['id']}/void", json={"reason": "raised in error"})
    assert void().json()["detail"]["code"] == "invoice_has_settlements"
    as_user(client, "checker")
    review(client, note["id"], "reject")
    assert void().json()["status"] == "Void"
    assert void().json()["detail"]["code"] == "invoice_not_voidable"


@pytest.mark.parametrize("as_of,bucket", [("2026-11-30", "current"), ("2026-12-01", "1-30"), ("2026-12-30", "1-30"), ("2026-12-31", "31-60"),
                                          ("2027-01-29", "31-60"), ("2027-01-30", "61-90"), ("2027-02-28", "61-90"), ("2027-03-01", "90+")])
def test_ageing_bucket_edges(client, as_of, bucket):
    issued_invoice(client)
    totals = client.get(f"{URL}/aging", params={"as_of": as_of}).json()["by_currency"]["USD"]
    assert [k for k, v in totals.items() if v == "110.00" and k != "total"] == [bucket]


def test_credit_notes_are_isolated_by_organization_and_permission(client):
    _, inv = issued_invoice(client)
    note = credit(client, inv["id"], "10.00").json()
    as_user(client, "other", org="org-b")
    assert credit(client, inv["id"], "1.00").status_code == 404 and review(client, note["id"]).status_code == 404
    assert client.get(f"{URL}/credit-notes").json() == []
    as_user(client, "reader", {"ar:credit:read"})
    assert len(client.get(f"{URL}/credit-notes", params={"invoice_id": inv["id"]}).json()) == 1
    assert credit(client, inv["id"], "1.00").status_code == 403 and review(client, note["id"]).status_code == 403
