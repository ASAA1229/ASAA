"""Payables controls: payment batches, purchase-order and invoice states, isolation and ageing. All data is TEMPORARY / TEST DATA."""
from decimal import Decimal

import pytest

from asaa_ap.config import get_settings
from tests.test_business_domains import PROC, act, active_supplier, issued_po

URL = "/api/v1/ap"
AP = PROC | {"ap:invoice:approve_exception", "ap:payment:write", "ap:payment:read", "ap:payment:approve", "ap:payment:record"}


@pytest.fixture
def supplier(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "ap_match_tolerance_amount", Decimal("0"))
    return active_supplier(client)


def capture(client, supplier, number="TD-1", total="600.00", **extra):
    act(client, "clerk", AP)
    return client.post(f"{URL}/supplier-invoices", json={"supplier_id": supplier, "invoice_number": number, "currency": "INR", "invoice_date": "2026-11-01", "due_date": "2026-11-30",
                                                         "tax_total": "0", "total": total, **extra})


def approved(client, supplier, number="TD-1", **extra):
    r = capture(client, supplier, number, **extra)
    assert r.status_code == 201, r.text
    path = f"{URL}/supplier-invoices/{r.json()['id']}"
    client.post(f"{path}/match")
    act(client, "approver", AP)
    r = client.post(f"{path}/review", json={"decision": "approve", "reason": "service received"})
    assert r.status_code == 200, r.text
    return r.json()


def batch(client, *ids, subject="maker"):
    act(client, subject, AP)
    return client.post(f"{URL}/payment-batches", json={"invoice_ids": list(ids)})


def invoice_status(client, invoice_id):
    return client.get(f"{URL}/supplier-invoices/{invoice_id}").json()["status"]


def test_payment_needs_three_people_and_settles_every_invoice_once(client, supplier):
    a, b = approved(client, supplier, "TD-1"), approved(client, supplier, "TD-2", total="400.50")
    r = batch(client, a["id"], b["id"], a["id"])  # a repeated id is paid once
    assert r.status_code == 201 and Decimal(r.json()["total"]) == Decimal("1000.50")
    path, pay = f"{URL}/payment-batches/{r.json()['id']}", {"payment_reference": "UTR-1"}
    assert batch(client, a["id"]).json()["detail"]["code"] == "invoice_not_payable"
    assert client.post(f"{path}/approve").status_code == 403
    act(client, "payer", AP)
    assert client.post(f"{path}/record-payment", json=pay).status_code == 409  # not approved yet
    act(client, "approver", AP)
    assert client.post(f"{path}/approve").json()["status"] == "Approved"
    assert client.post(f"{path}/approve").status_code == 409
    for who in ("approver", "maker"):
        act(client, who, AP)
        assert client.post(f"{path}/record-payment", json=pay).status_code == 403
    act(client, "payer", AP)
    assert client.post(f"{path}/record-payment", json=pay).json()["status"] == "Paid"
    assert client.post(f"{path}/record-payment", json=pay).status_code == 409
    assert client.post(f"{path}/cancel", json={"reason": "too late"}).status_code == 409
    assert {invoice_status(client, i["id"]) for i in (a, b)} == {"Paid"}


def test_cancelling_a_batch_releases_its_invoices(client, supplier):
    inv = approved(client, supplier)
    b = batch(client, inv["id"]).json()
    assert invoice_status(client, inv["id"]) == "In Payment Batch"
    assert client.post(f"{URL}/payment-batches/{b['id']}/cancel", json={"reason": "wrong bank"}).json()["status"] == "Cancelled"
    assert invoice_status(client, inv["id"]) == "Approved"
    assert batch(client, inv["id"]).status_code == 201
    assert [x["status"] for x in client.get(f"{URL}/payment-batches", params={"status": "Draft"}).json()] == ["Draft"]


def test_batches_refuse_unknown_unapproved_and_mixed_currency_invoices(client, supplier):
    ok, usd = approved(client, supplier), approved(client, supplier, "TD-2", currency="USD")
    captured = capture(client, supplier, "TD-3").json()
    assert batch(client, ok["id"], "missing").status_code == 404
    assert batch(client, ok["id"], captured["id"]).json()["detail"]["invoice_ids"] == [captured["id"]]
    assert batch(client, ok["id"], usd["id"]).json()["detail"]["code"] == "mixed_currencies"
    assert invoice_status(client, ok["id"]) == "Approved"


def test_match_exception_needs_the_extra_permission_and_another_person(client, supplier):
    inv = capture(client, supplier).json()
    path, ok = f"{URL}/supplier-invoices/{inv['id']}", {"decision": "approve", "reason": "service received"}
    act(client, "approver", AP)
    assert client.post(f"{path}/review", json=ok).status_code == 409  # not matched yet
    assert client.post(f"{path}/match").json()["match_result"]["exceptions"] == ["no_purchase_order"]
    act(client, "clerk", AP)
    assert client.post(f"{path}/review", json=ok).status_code == 403
    act(client, "approver", AP - {"ap:invoice:approve_exception"})
    assert client.post(f"{path}/review", json=ok).status_code == 403
    act(client, "approver", AP)
    assert client.post(f"{path}/review", json=ok).json()["status"] == "Approved"
    assert client.post(f"{path}/match").status_code == 409


def test_matching_is_refused_until_the_owner_sets_a_tolerance(client, supplier, monkeypatch):
    inv = capture(client, supplier).json()
    monkeypatch.setattr(get_settings(), "ap_match_tolerance_amount", None)
    assert client.post(f"{URL}/supplier-invoices/{inv['id']}/match").json()["detail"]["code"] == "policy_not_configured"


def test_a_second_invoice_cannot_reuse_received_value(client, supplier):
    po = issued_po(client, supplier)
    act(client, "receiver", AP)
    client.post(f"{URL}/goods-receipts", json={"purchase_order_id": po["id"], "received_date": "2026-11-01", "lines": [{"po_line_id": po["lines"][0]["id"], "quantity": "6"}]})
    match = lambda i: client.post(f"{URL}/supplier-invoices/{i['id']}/match").json()
    assert match(capture(client, supplier, "TD-1", purchase_order_id=po["id"]).json())["status"] == "Matched"
    second = match(capture(client, supplier, "TD-2", total="0.01", purchase_order_id=po["id"]).json())
    assert second["status"] == "Exception" and second["match_result"]["exceptions"] == ["invoice_exceeds_received_value"]


@pytest.mark.parametrize("change,status", [
    ({"due_date": "2026-11-01"}, 201), ({"due_date": "2026-10-31"}, 422), ({"tax_total": "599.99"}, 201), ({"tax_total": "600.00"}, 422),
    ({"total": "0"}, 422), ({"total": "-1"}, 422), ({"currency": "R$"}, 422), ({"supplier_id": "missing"}, 404), ({"purchase_order_id": "missing"}, 404), ({"unexpected": 1}, 422)])
def test_invoice_capture_validation(client, supplier, change, status):
    assert capture(client, supplier, **change).status_code == status


def test_duplicate_invoice_and_currency_mismatch_are_refused(client, supplier):
    po = issued_po(client, supplier)
    assert capture(client, supplier).status_code == 201
    assert capture(client, supplier).json()["detail"]["code"] == "duplicate_supplier_invoice"
    assert capture(client, supplier, "TD-2", purchase_order_id=po["id"], currency="USD").json()["detail"]["code"] == "currency_mismatch"


def test_goods_receipt_limits(client, supplier):
    po = issued_po(client, supplier)
    line = po["lines"][0]["id"]
    act(client, "receiver", AP)
    receive = lambda *q, line_id=line: client.post(f"{URL}/goods-receipts", json={"purchase_order_id": po["id"], "received_date": "2026-11-01", "lines": [{"po_line_id": line_id, "quantity": x} for x in q]})
    assert receive("1", line_id="other").json()["detail"]["code"] == "unknown_po_line"
    assert receive("6", "4.001").json()["detail"]["remaining"] == "10.000"  # lines of one receipt are added up
    assert receive("0").status_code == 422
    assert receive("6", "4").status_code == 201
    assert receive("0.001").status_code == 409
    assert len(client.get(f"{URL}/goods-receipts", params={"purchase_order_id": po["id"]}).json()) == 1


def test_purchase_order_cancel_rules(client, supplier):
    fresh, received, invoiced = (issued_po(client, supplier) for _ in range(3))
    act(client, "receiver", AP)
    client.post(f"{URL}/goods-receipts", json={"purchase_order_id": received["id"], "received_date": "2026-11-01", "lines": [{"po_line_id": received["lines"][0]["id"], "quantity": "1"}]})
    capture(client, supplier, purchase_order_id=invoiced["id"])
    cancel = lambda po: client.post(f"{URL}/purchase-orders/{po['id']}/cancel", json={"reason": "not needed"})
    assert cancel(received).json()["detail"]["code"] == "goods_already_received"
    assert cancel(invoiced).json()["detail"]["code"] == "invoices_reference_purchase_order"
    assert cancel(fresh).json()["status"] == "Cancelled"
    assert cancel(fresh).status_code == 409
    assert len(client.get(f"{URL}/purchase-orders", params={"status": "Issued", "supplier_id": supplier}).json()) == 2


def test_purchase_order_review_and_issue_states(client, supplier):
    act(client, "buyer", AP)
    new = {"supplier_id": supplier, "currency": "INR", "lines": [{"description": "TEST DATA", "quantity": "3", "unit_of_measure": "each", "unit_price": "0.335"}]}
    assert client.post(f"{URL}/purchase-orders", json=new).status_code == 422
    new["lines"][0]["unit_price"] = "0.33"
    po = client.post(f"{URL}/purchase-orders", json=new).json()
    path = f"{URL}/purchase-orders/{po['id']}"
    assert Decimal(po["total"]) == Decimal("0.99")
    assert client.post(f"{path}/issue").status_code == 409
    assert client.post(f"{path}/review", json={"decision": "approve", "reason": "own"}).status_code == 403
    act(client, "approver", AP)
    assert client.post(f"{path}/review", json={"decision": "reject", "reason": "over budget"}).json()["status"] == "Rejected"
    assert client.post(f"{path}/review", json={"decision": "approve", "reason": "changed mind"}).status_code == 409
    assert client.post(f"{URL}/purchase-orders", json={**new, "purchase_request_id": "missing"}).json()["detail"]["code"] == "purchase_request_not_approved"


def test_other_organizations_see_and_change_nothing(client, supplier):
    inv = approved(client, supplier)
    b = batch(client, inv["id"]).json()
    act(client, "outsider", AP, org="org-b")
    for kind in ("purchase-orders", "supplier-invoices", "payment-batches", "goods-receipts"):
        assert client.get(f"{URL}/{kind}").json() == []
    assert client.get(f"{URL}/supplier-invoices/{inv['id']}").status_code == 404
    assert client.post(f"{URL}/payment-batches/{b['id']}/approve").status_code == 404
    assert client.post(f"{URL}/payment-batches", json={"invoice_ids": [inv["id"]]}).status_code == 404


@pytest.mark.parametrize("as_of,bucket", [("2026-11-30", "current"), ("2026-12-01", "1-30"), ("2026-12-30", "1-30"), ("2026-12-31", "31-60"), ("2027-01-29", "31-60"),
                                          ("2027-01-30", "61-90"), ("2027-02-28", "61-90"), ("2027-03-01", "90+")])
def test_payables_ageing_bucket_edges(client, supplier, as_of, bucket):
    approved(client, supplier)
    capture(client, supplier, "TD-2")  # not approved: not payable yet, so not aged
    totals = client.get(f"{URL}/aging", params={"as_of": as_of}).json()["by_currency"]["INR"]
    assert totals["invoice_count"] == 1 and [k for k, v in totals.items() if v == "600.00" and k != "total"] == [bucket]
