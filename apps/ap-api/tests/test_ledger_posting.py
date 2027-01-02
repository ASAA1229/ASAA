"""Subledger posting: every business document that moves money writes one balanced, traceable journal to accounts the organization chose;
organizations without posting accounts keep the earlier behaviour. All rows are TEST DATA."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from asaa_ap.database import get_db
from asaa_ap.main import app
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal
from asaa_ledger import posting
from asaa_ledger.models import GLJournal
from asaa_people.models import PayrollEntryLine

GL = "/api/v1/gl"
TODAY = datetime.now(timezone.utc).date()
YEAR = TODAY.year
START = f"{YEAR}-01-01"
DAY = f"{YEAR}-01-01"
ALL = frozenset("""
gl:account:read gl:account:write gl:period:read gl:period:write gl:period:close gl:period:reopen gl:journal:read gl:journal:write gl:journal:post gl:journal:reverse gl:report:read
supplier:write supplier:read supplier:status supplier:verify ap:invoice:write ap:invoice:read ap:invoice:match ap:invoice:review ap:invoice:approve_exception
ap:payment:write ap:payment:approve ap:payment:record ap:payment:read ar:customer:write ar:invoice:write ar:invoice:read ar:invoice:issue ar:invoice:void ar:receipt:write
ar:receipt:read ar:receipt:allocate ar:credit:write ar:credit:approve ar:debit:write ar:debit:approve ar:refund:write ar:refund:approve ar:refund:record expense:claim:write
expense:claim:read expense:claim:submit expense:claim:review expense:claim:reimburse payroll:period:write payroll:run:write payroll:entry:write payroll:run:submit
payroll:run:approve payroll:run:close payroll:rules:write payroll:rules:approve payroll:read hr:employee:write
""".split())
CHART = [("1000", "asset"), ("1100", "asset"), ("1200", "asset"), ("2000", "liability"), ("2100", "liability"), ("2200", "liability"), ("2300", "liability"), ("2310", "liability"),
         ("3000", "equity"), ("4000", "income"), ("4100", "income"), ("4200", "income"), ("5000", "expense"), ("5100", "expense"), ("5110", "expense"), ("5200", "expense"), ("5300", "expense")]
MAPS = {
    "ap": [("payable", "2000"), ("purchases", "5000"), ("bank", "1000"), ("input_tax", "1200")],
    "ar": [("receivable", "1100"), ("revenue", "4000"), ("bank", "1000"), ("output_tax", "2100"), ("credit_notes", "4100"), ("debit_notes", "4200")],
    "expense": [("expenses", "5100"), ("employee_payable", "2200"), ("bank", "1000"), ("expenses:TRAVEL", "5110")],
    "payroll": [("salary_expense", "5200"), ("net_pay_payable", "2200"), ("deductions_payable", "2300"), ("deductions_payable:T1", "2310"),
                ("contribution_expense", "5300"), ("contribution_payable", "2300")],
}


def act(client, subject, org="org-a", perms=ALL):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


def ok(response, status=None):
    assert response.status_code == status if status else response.is_success, response.text
    return response.json()


def code(response, status=409):
    assert response.status_code == status, response.text
    return response.json()["detail"]["code"]


def db():
    return next(app.dependency_overrides[get_db]())


@pytest.fixture
def books(client):
    """A chart of accounts and one open period for the year; no posting accounts yet."""
    act(client, "accountant")
    accounts = {c: ok(client.post(f"{GL}/accounts", json={"code": c, "name": f"TEST DATA {c}", "account_type": kind}))["id"] for c, kind in CHART}
    accounts["period"] = ok(client.post(f"{GL}/periods", json={"code": str(YEAR), "start_date": START, "end_date": f"{YEAR}-12-31"}))["id"]
    return accounts


def choices(accounts, area, without=(), **replace):
    out = []
    for name, account in MAPS[area]:
        key, _, detail = name.partition(":")
        if name not in without:
            out.append({"key": key, "detail": detail or None, "account_id": accounts[replace.get(key, account)]})
    return out


def start_posting(client, accounts, area, start=START, **kwargs):
    act(client, "accountant")
    row = ok(client.post(f"{GL}/posting-accounts/{area}", json={"start_date": start, "accounts": choices(accounts, area, **kwargs)}), 201)
    act(client, "controller")
    return ok(client.post(f"{GL}/posting-accounts/{row['id']}/review", json={"decision": "approve", "reason": "TEST DATA policy"}))


def journals(client, source_id=None, org="org-a"):
    act(client, "auditor", org, {"gl:journal:read"})
    return ok(client.get(f"{GL}/journals", params={"source_id": source_id} if source_id else {}))


def amounts(accounts, journal):
    by_id = {v: k for k, v in accounts.items()}
    return {(by_id[l["account_id"]], "Dr" if Decimal(l["debit"]) else "Cr"): (l["debit"] if Decimal(l["debit"]) else l["credit"]) for l in journal["lines"]}


def supplier_invoice(client, number="INV-1", total="118.00", tax="18.00", day=DAY, approve=True, **extra):
    """Captured by 'ap-clerk', approved by 'ap-boss' as a match exception (there is no purchase order)."""
    act(client, "ap-clerk")
    s = ok(client.post("/api/v1/ap/suppliers", json={"legal_name": f"TEST DATA Supplier {number}"}))
    for status, who in (("Pending Verification", "ap-clerk"), ("Active", "ap-boss")):
        act(client, who)
        s = ok(client.post(f"/api/v1/ap/suppliers/{s['id']}/status", json={"expected_version": s["version"], "status": status, "reason": "TEST DATA"}))
    act(client, "ap-clerk")
    row = ok(client.post("/api/v1/ap/supplier-invoices", json={"supplier_id": s["id"], "invoice_number": number, "currency": "INR", "invoice_date": day, "due_date": "2099-01-01",
                                                               "tax_total": tax, "total": total}))
    act(client, "ap-boss")
    from asaa_payables.models import SupplierInvoice
    session = db()
    session.get(SupplierInvoice, row["id"]).status = "Exception"  # matching needs the owner's tolerance setting; not what is tested here
    session.commit()
    return row, (review_invoice(client, row["id"], **extra) if approve else None)


def review_invoice(client, invoice_id, **extra):
    act(client, "ap-boss")
    return client.post(f"/api/v1/ap/supplier-invoices/{invoice_id}/review", json={"decision": "approve", "reason": "TEST DATA ok", **extra})


def invoice_status(client, invoice_id):
    act(client, "ap-boss")
    return ok(client.get(f"/api/v1/ap/supplier-invoices/{invoice_id}"))["status"]


def customer_invoice(client, number="S-1", price="100.00", tax="18.00", issuer="ar-boss", day=DAY):
    act(client, "ar-clerk")
    customer = ok(client.post("/api/v1/ar/customers", json={"legal_name": f"TEST DATA Customer {number}"}))
    row = ok(client.post("/api/v1/ar/invoices", json={"customer_id": customer["id"], "invoice_number": number, "currency": "INR", "issue_date": day, "due_date": "2099-01-01",
                                                      "lines": [{"description": "TEST DATA work", "quantity": "1", "unit_price": price, "tax_amount": tax}]}))
    act(client, issuer)
    return row, client.post(f"/api/v1/ar/invoices/{row['id']}/issue", json={"expected_version": row["version"], "reason": "TEST DATA issue"})


def payroll_run(client, entries, rules=None, name="P1"):
    act(client, "hr-clerk")
    period = ok(client.post("/api/v1/payroll/periods", json={"period_code": name, "start_date": f"{YEAR}-01-01", "end_date": f"{YEAR}-01-31"}))
    run = ok(client.post("/api/v1/payroll/runs", json={"period_id": period["id"], "run_code": f"{name}-RUN", "currency": "INR"}))
    for i, (gross, deducted) in enumerate(entries):
        e = ok(client.post("/api/v1/hr/employees", json={"first_name": "TEST", "last_name": f"{name} {i}", "employment_type": "Employee"}))
        ok(client.post(f"/api/v1/payroll/runs/{run['id']}/entries", json={"employee_id": e["id"], "currency": "INR", "gross_amount": gross, "deduction_total": deducted,
                                                                         "net_amount": str(Decimal(gross) - Decimal(deducted))}))
    if rules:
        rule_set = ok(client.post("/api/v1/payroll/rule-sets", json={"code": name, "currency": "INR", "effective_from": f"{YEAR}-01-01", "rounding_mode": "half_up", "lines": rules}))
        act(client, "hr-boss")
        ok(client.post(f"/api/v1/payroll/rule-sets/{rule_set['id']}/decision", json={"decision": "Approved"}))
        act(client, "hr-clerk")
        ok(client.post(f"/api/v1/payroll/runs/{run['id']}/calculate"))
    return run


def submit_and_approve(client, run, **extra):
    act(client, "hr-clerk")
    ok(client.post(f"/api/v1/payroll/runs/{run['id']}/submit", json={}))
    return approve_run(client, run, **extra)


def approve_run(client, run, **extra):
    act(client, "hr-boss")
    return client.post(f"/api/v1/payroll/runs/{run['id']}/decision", json={"decision": "Approved", **extra})


# ---- choosing the accounts -----------------------------------------------------------------------------------------------

def test_posting_accounts_need_a_second_person_and_replace_the_earlier_choice(client, books):
    act(client, "accountant")
    row = ok(client.post(f"{GL}/posting-accounts/ap", json={"start_date": START, "accounts": choices(books, "ap")}), 201)
    assert client.post(f"{GL}/posting-accounts/{row['id']}/review", json={"decision": "approve", "reason": "self"}).status_code == 403
    assert code(client.post(f"{GL}/posting-accounts/ap", json={"start_date": START, "accounts": choices(books, "ap")})) == "posting_accounts_pending"
    act(client, "controller")
    ok(client.post(f"{GL}/posting-accounts/{row['id']}/review", json={"decision": "approve", "reason": "policy"}))
    act(client, "accountant")
    assert code(client.post(f"{GL}/posting-accounts/ap", json={"start_date": f"{YEAR}-02-01", "accounts": choices(books, "ap")})) == "posting_start_fixed"
    start_posting(client, books, "ap", purchases="5100")
    act(client, "accountant")
    area = next(a for a in ok(client.get(f"{GL}/posting-accounts")) if a["area"] == "ap")
    assert area["pending"] is None and {a["key"]: a["account_id"] for a in area["active"]["accounts"]}["purchases"] == books["5100"]
    actions = [e.action for e in db().scalars(select(AuditEvent)).all()]
    assert actions.count("gl_posting_accounts.proposed") == 2 and actions.count("gl_posting_accounts.reviewed") == 2


def test_invalid_posting_accounts_are_refused_with_a_reason(client, books):
    act(client, "accountant")
    send = lambda accounts, area="ap": client.post(f"{GL}/posting-accounts/{area}", json={"start_date": START, "accounts": accounts})  # noqa: E731
    missing = send(choices(books, "ap", without=("payable",)))
    assert code(missing, 422) == "posting_accounts_incomplete" and "Supplier payables" in missing.json()["detail"]["message"]
    assert code(send(choices(books, "ap", payable="4000")), 422) == "posting_account_type"
    assert code(send(choices(books, "ap", bank="2000")), 422) == "bank_account_reused"
    assert code(send([*choices(books, "ap"), {"key": "salary_expense", "account_id": books["5200"]}]), 422) == "unknown_posting_key"
    assert code(send([*choices(books, "ap"), {"key": "payable", "account_id": books["2000"]}]), 422) == "duplicate_posting_key"
    assert send(choices(books, "ap"), "stock").status_code == 404
    ok(client.patch(f"{GL}/accounts/{books['5000']}", json={"is_active": False}))
    assert code(send(choices(books, "ap"))) == "account_not_postable"


def test_only_the_right_roles_choose_approve_or_post(client, books):
    act(client, "reader", perms={"gl:account:read", "gl:journal:read", "gl:report:read"})
    assert client.get(f"{GL}/posting-accounts").status_code == 200
    assert client.post(f"{GL}/posting-accounts/ap", json={"start_date": START, "accounts": choices(books, "ap")}).status_code == 403
    assert client.post(f"{GL}/unposted-documents/post", json={"source_event": "ap_invoice.approved", "source_id": "x"}).status_code == 403
    act(client, "nobody", perms={"ap:invoice:read"})
    assert client.get(f"{GL}/posting-accounts").status_code == 403 and client.get(f"{GL}/unposted-documents").status_code == 403
    act(client, "accountant", perms={"gl:account:read", "gl:account:write"})
    row = ok(client.post(f"{GL}/posting-accounts/ap", json={"start_date": START, "accounts": choices(books, "ap")}), 201)
    act(client, "accountant-2", perms={"gl:account:read", "gl:account:write"})
    for step, body in (("review", {"decision": "approve", "reason": "no right"}), ("stop", {"reason": "no right"}), ("withdraw", {})):
        assert client.post(f"{GL}/posting-accounts/{row['id']}/{step}", json=body).status_code == 403
    act(client, "accountant")
    assert ok(client.post(f"{GL}/posting-accounts/{row['id']}/withdraw"))["status"] == "Withdrawn"


# ---- documents -----------------------------------------------------------------------------------------------------------

def test_without_posting_accounts_nothing_changes(client):
    _, approved = supplier_invoice(client)
    assert ok(approved)["status"] == "Approved"
    row, issued = customer_invoice(client, issuer="ar-clerk")
    assert ok(issued)["status"] == "Issued"
    act(client, "ar-boss")
    assert ok(client.post(f"/api/v1/ar/invoices/{row['id']}/void", json={"reason": "TEST DATA"}))["status"] == "Void"
    assert ok(submit_and_approve(client, payroll_run(client, [("1000.00", "100.00")])))["status"] == "Approved"
    assert journals(client) == []


def test_supplier_invoice_and_payment_post_balanced_traceable_journals(client, books):
    start_posting(client, books, "ap")
    row, approved = supplier_invoice(client)
    ok(approved)
    [journal] = journals(client, row["id"])
    assert journal["status"] == "Posted" and journal["created_by"] == "ap-clerk" and journal["posted_by"] == "ap-boss"
    assert (journal["source_type"], journal["source_event"], journal["source_reference"], journal["entry_date"]) == ("ap", "ap_invoice.approved", "INV-1", DAY)
    assert amounts(books, journal) == {("5000", "Dr"): "100.00", ("1200", "Dr"): "18.00", ("2000", "Cr"): "118.00"}
    act(client, "ap-clerk")
    batch = ok(client.post("/api/v1/ap/payment-batches", json={"invoice_ids": [row["id"]]}))
    act(client, "ap-boss")
    ok(client.post(f"/api/v1/ap/payment-batches/{batch['id']}/approve"))
    act(client, "cashier")
    ok(client.post(f"/api/v1/ap/payment-batches/{batch['id']}/record-payment", json={"payment_reference": "UTR-1"}))
    [paid] = journals(client, batch["id"])
    assert paid["status"] == "Posted" and amounts(books, paid) == {("2000", "Dr"): "118.00", ("1000", "Cr"): "118.00"}
    act(client, "controller")
    ledger = ok(client.get(f"{GL}/accounts/{books['2000']}/ledger", params={"currency": "INR"}))
    assert ledger["closing_balance"] == "0.00"
    assert [(e["source_event"], e["source_id"]) for e in ledger["entries"]] == [("ap_invoice.approved", row["id"]), ("ap_payment.recorded", batch["id"])]
    assert ok(client.get(f"{GL}/trial-balance"))["currencies"][0]["balanced"] is True
    audited = [e for e in db().scalars(select(AuditEvent).where(AuditEvent.action == "gl_journal.posted")).all()]
    assert {e.details["source_id"] for e in audited} == {row["id"], batch["id"]}


def test_customer_documents_post_and_reconcile_with_the_customer_balance(client, books):
    start_posting(client, books, "ar")
    row, issued = customer_invoice(client)
    ok(issued)
    assert amounts(books, journals(client, row["id"])[0]) == {("1100", "Dr"): "118.00", ("4000", "Cr"): "100.00", ("2100", "Cr"): "18.00"}
    made = {}
    for kind, amount in (("debit-notes", "12.00"), ("credit-notes", "30.00")):
        act(client, "ar-clerk")
        made[kind] = ok(client.post(f"/api/v1/ar/{kind}", json={"invoice_id": row["id"], "amount": amount, "reason": "TEST DATA"}))["id"]
        act(client, "ar-boss")
        ok(client.post(f"/api/v1/ar/{kind}/{made[kind]}/review", json={"decision": "approve", "reason": "TEST DATA"}))
    assert amounts(books, journals(client, made["debit-notes"])[0]) == {("1100", "Dr"): "12.00", ("4200", "Cr"): "12.00"}
    assert amounts(books, journals(client, made["credit-notes"])[0]) == {("4100", "Dr"): "30.00", ("1100", "Cr"): "30.00"}
    act(client, "ar-clerk")
    receipt = ok(client.post("/api/v1/ar/receipts", json={"customer_id": row["customer_id"], "currency": "INR", "amount": "110.00", "received_date": DAY,
                                                          "allocations": [{"invoice_id": row["id"], "amount": "100.00"}]}))
    [draft] = journals(client, receipt["id"])
    assert draft["status"] == "Draft"  # one person recorded it, so a second person posts it
    act(client, "ar-clerk")
    assert client.post(f"{GL}/journals/{draft['id']}/post").status_code == 403
    act(client, "controller")
    ok(client.post(f"{GL}/journals/{draft['id']}/post"))
    act(client, "ar-clerk")
    refund = ok(client.post("/api/v1/ar/refunds", json={"receipt_id": receipt["id"], "amount": "10.00", "reason": "TEST DATA"}))
    act(client, "ar-boss")
    ok(client.post(f"/api/v1/ar/refunds/{refund['id']}/review", json={"decision": "approve", "reason": "TEST DATA"}))
    assert journals(client, refund["id"]) == []  # approved is not paid
    act(client, "cashier")
    ok(client.post(f"/api/v1/ar/refunds/{refund['id']}/record-payment", json={"payment_reference": "R-1"}))
    assert amounts(books, journals(client, refund["id"])[0]) == {("1100", "Dr"): "10.00", ("1000", "Cr"): "10.00"}
    act(client, "controller")
    statement = ok(client.get(f"/api/v1/ar/customers/{row['customer_id']}/statement"))["closing_balance_by_currency"]["INR"]
    assert ok(client.get(f"{GL}/accounts/{books['1100']}/ledger", params={"currency": "INR"}))["closing_balance"] == statement == "0.00"


def test_rejected_documents_do_not_post(client, books):
    start_posting(client, books, "ap")
    row, _ = supplier_invoice(client, approve=False)
    ok(client.post(f"/api/v1/ap/supplier-invoices/{row['id']}/review", json={"decision": "reject", "reason": "TEST DATA"}))
    assert journals(client) == []


def test_voiding_an_invoice_reverses_its_journal_and_never_edits_it(client, books):
    start_posting(client, books, "ar")
    row, issued = customer_invoice(client)
    ok(issued)
    [original] = journals(client, row["id"])
    act(client, "controller")
    ok(client.post(f"{GL}/posting-accounts/{next(a for a in ok(client.get(f'{GL}/posting-accounts')) if a['area'] == 'ar')['active']['id']}/stop", json={"reason": "TEST DATA stop"}))
    act(client, "ar-boss")
    ok(client.post(f"/api/v1/ar/invoices/{row['id']}/void", json={"reason": "TEST DATA"}))  # still reversed although posting has stopped
    reversal = next(j for j in journals(client, row["id"]) if j["id"] != original["id"])
    assert reversal["status"] == "Posted" and reversal["reversal_of_id"] == original["id"] and reversal["entry_date"] == TODAY.isoformat()
    assert amounts(books, reversal) == {("1100", "Cr"): "118.00", ("4000", "Dr"): "100.00", ("2100", "Dr"): "18.00"}
    after = next(j for j in journals(client, row["id"]) if j["id"] == original["id"])
    assert after == {**original, "reversed_by_id": reversal["id"]}
    act(client, "controller")
    tb = ok(client.get(f"{GL}/trial-balance"))["currencies"][0]
    assert all(a["balance_debit"] == a["balance_credit"] == "0.00" for a in tb["accounts"])


def test_an_invoice_made_and_issued_by_one_person_waits_as_a_protected_draft(client, books):
    start_posting(client, books, "ar")
    row, issued = customer_invoice(client, issuer="ar-clerk")
    ok(issued)
    [draft] = journals(client, row["id"])
    assert draft["status"] == "Draft"
    act(client, "ar-clerk")
    body = {"entry_date": DAY, "currency": "INR", "description": "x", "lines": [{"account_id": books["1100"], "debit": "1.00"}, {"account_id": books["4000"], "credit": "1.00"}]}
    assert code(client.put(f"{GL}/journals/{draft['id']}", json=body)) == "journal_from_document"
    assert code(client.post(f"{GL}/journals/{draft['id']}/cancel")) == "journal_from_document"
    act(client, "controller")
    assert code(client.post(f"{GL}/periods/{books['period']}/close")) == "draft_journals_in_period"  # it cannot be forgotten at period end
    act(client, "ar-boss")
    ok(client.post(f"/api/v1/ar/invoices/{row['id']}/void", json={"reason": "TEST DATA"}))
    assert [j["status"] for j in journals(client, row["id"])] == ["Cancelled"]  # it never reached the ledger, so there is nothing to reverse


def test_expense_claim_and_reimbursement_post_by_category(client, books):
    start_posting(client, books, "expense")
    for category, account in (("travel", "5110"), ("meals", "5100")):
        act(client, "employee-1")
        claim = ok(client.post("/api/v1/workforce-finance/expenses", json={"expense_date": DAY, "category_code": category, "description": "TEST DATA", "amount": "45.50", "currency": "INR"}))
        claim = ok(client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/submit", json={"expected_version": claim["version"], "reason": "TEST DATA"}))
        act(client, "manager-1")
        claim = ok(client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/review", json={"expected_version": claim["version"], "decision": "approve", "reason": "TEST DATA"}))
        act(client, "cashier")
        ok(client.post(f"/api/v1/workforce-finance/expenses/{claim['id']}/reimburse", json={"expected_version": claim["version"], "reimbursement_reference": "TEST-UTR"}))
        by_event = {j["source_event"]: j for j in journals(client, claim["id"])}
        assert amounts(books, by_event["expense_claim.approved"]) == {(account, "Dr"): "45.50", ("2200", "Cr"): "45.50"}
        assert amounts(books, by_event["expense_claim.reimbursed"]) == {("2200", "Dr"): "45.50", ("1000", "Cr"): "45.50"}
        assert {j["status"] for j in by_event.values()} == {"Posted"}


# Rates below are illustrative test numbers only.
RULES = [{"line_type": "tax", "code": "T1", "basis": "gross", "rate": "0.100000"}, {"line_type": "deduction", "code": "D1", "basis": "gross", "rate": "0.033333"},
         {"line_type": "contribution", "code": "C1", "basis": "gross", "rate": "0.050000", "borne_by": "employer"}]


def test_payroll_run_posts_one_journal_of_rounded_totals_without_naming_anyone(client, books):
    start_posting(client, books, "payroll")
    run = payroll_run(client, [("1000.01", "0.00"), ("2000.05", "0.00"), ("333.33", "0.00")], RULES)
    ok(submit_and_approve(client, run))
    [journal] = journals(client, run["id"])
    assert journal["status"] == "Posted" and journal["entry_date"] == f"{YEAR}-01-31" and journal["source_reference"] == "P1-RUN"
    found = amounts(books, journal)
    # Each person's line is rounded once and the cents are added up: 100.00 + 200.01 + 33.33, and 33.33 + 66.67 + 11.11.
    assert found[("5200", "Dr")] == "3333.39" and found[("2310", "Cr")] == "333.34"
    session = db()
    lines = session.scalars(select(PayrollEntryLine).where(PayrollEntryLine.run_id == run["id"])).all()
    deducted, employer = sum(l.amount for l in lines if l.code == "D1"), sum(l.amount for l in lines if l.code == "C1")
    assert found[("2300", "Cr")] == str(deducted + employer) and found[("5300", "Dr")] == str(employer)
    assert found[("2200", "Cr")] == str(Decimal("3333.39") - Decimal("333.34") - deducted)
    assert sum(Decimal(l["debit"]) for l in journal["lines"]) == sum(Decimal(l["credit"]) for l in journal["lines"]) == Decimal(journal["total"])
    act(client, "hr-boss")
    assert code(approve_run(client, run)) == "payroll_run_not_in_review"
    ok(client.post(f"/api/v1/payroll/runs/{run['id']}/close"))
    assert len(journals(client, run["id"])) == 1


def test_payroll_changed_after_calculation_must_be_calculated_again(client, books):
    start_posting(client, books, "payroll")
    run = payroll_run(client, [("1000.00", "0.00")], RULES)
    act(client, "hr-clerk")
    [entry] = ok(client.get(f"/api/v1/payroll/runs/{run['id']}/entries"))
    ok(client.patch(f"/api/v1/payroll/entries/{entry['id']}", json={"currency": "INR", "gross_amount": "2000.00", "deduction_total": "0.00", "net_amount": "2000.00"}))
    assert code(submit_and_approve(client, run)) == "payroll_lines_out_of_date"
    act(client, "hr-boss")
    assert ok(client.get("/api/v1/payroll/runs"))[0]["status"] == "In Review"


# ---- refusals leave the document unchanged --------------------------------------------------------------------------------

def test_missing_account_stops_the_step_and_names_the_account(client, books):
    start_posting(client, books, "ap", without=("input_tax",))
    row, refused = supplier_invoice(client)
    assert code(refused) == "posting_account_missing"
    assert "Tax on purchases" in refused.json()["detail"]["message"] and "Posting accounts" in refused.json()["detail"]["message"]
    assert invoice_status(client, row["id"]) == "Exception" and journals(client) == []
    _, untaxed = supplier_invoice(client, "INV-2", tax="0.00")
    ok(untaxed)  # no tax on it, so no tax account is needed
    start_posting(client, books, "ap")
    ok(review_invoice(client, row["id"]))
    assert len(journals(client, row["id"])) == 1


def test_closed_or_missing_period_stops_the_step_until_a_valid_posting_date_is_given(client, books):
    start_posting(client, books, "ap", start=f"{YEAR - 1}-12-01")
    row, refused = supplier_invoice(client, day=f"{YEAR - 1}-12-20")
    assert code(refused) == "no_period"
    act(client, "accountant")
    old = ok(client.post(f"{GL}/periods", json={"code": "OLD", "start_date": f"{YEAR - 1}-12-01", "end_date": f"{YEAR - 1}-12-31"}))
    act(client, "controller")
    ok(client.post(f"{GL}/periods/{old['id']}/close"))
    refused = review_invoice(client, row["id"])
    assert code(refused) == "period_closed" and "OLD is closed" in refused.json()["detail"]["message"]
    assert invoice_status(client, row["id"]) == "Exception"
    assert code(review_invoice(client, row["id"], posting_date=f"{YEAR - 1}-12-01"), 422) == "posting_date_before_document"
    ok(review_invoice(client, row["id"], posting_date=DAY))
    [journal] = journals(client, row["id"])
    assert journal["entry_date"] == DAY and journal["period_id"] == books["period"]


def test_documents_before_the_start_date_are_refused_and_a_future_start_posts_nothing(client, books):
    start_posting(client, books, "ap")
    _, refused = supplier_invoice(client, day=f"{YEAR - 1}-12-20")
    assert code(refused) == "before_posting_start"
    start_posting(client, books, "ar", start=(TODAY + timedelta(days=40)).isoformat())
    _, issued = customer_invoice(client)
    ok(issued)
    assert journals(client) == []


def test_a_document_is_posted_only_once(client, books, monkeypatch):
    start_posting(client, books, "ap")
    row, approved = supplier_invoice(client)
    ok(approved)
    act(client, "controller")
    again = {"source_event": "ap_invoice.approved", "source_id": row["id"]}
    assert code(client.post(f"{GL}/unposted-documents/post", json=again)) == "already_posted"
    session = db()
    session.add(GLJournal(organization_id="org-a", journal_number="JE-X", entry_date=date(YEAR, 1, 1), currency="INR", description="x", status="Draft", total=1, created_by="x",
                          source_event="ap_invoice.approved", source_id=row["id"]))
    with pytest.raises(Exception, match="(?i)unique"):  # the database refuses it too, whatever the code does
        session.commit()
    session.rollback()
    assert len(journals(client, row["id"])) == 1


def test_documents_approved_before_the_accounts_are_listed_and_posted_later(client, books):
    row, approved = supplier_invoice(client)
    ok(approved)
    old, approved = supplier_invoice(client, "INV-OLD", day=f"{YEAR - 1}-12-20")
    ok(approved)
    run = payroll_run(client, [("1000.00", "100.00")])
    ok(submit_and_approve(client, run))
    act(client, "controller")
    assert ok(client.get(f"{GL}/unposted-documents")) == []  # posting is not set up, so nothing is missing
    start_posting(client, books, "ap")
    start_posting(client, books, "payroll")
    listed = ok(client.get(f"{GL}/unposted-documents"))
    assert {(i["source_event"], i["source_id"], i["total"]) for i in listed} == {("ap_invoice.approved", row["id"], "118.00"), ("payroll_run.approved", run["id"], "1000.00")}
    for item in listed:
        posted = ok(client.post(f"{GL}/unposted-documents/post", json={"source_event": item["source_event"], "source_id": item["source_id"]}), 201)
        assert posted["status"] == "Posted" and posted["posted_by"] == "controller"
    assert ok(client.get(f"{GL}/unposted-documents")) == []
    assert code(client.post(f"{GL}/unposted-documents/post", json={"source_event": "ap_invoice.approved", "source_id": old["id"]})) == "before_posting_start"
    pending, _ = supplier_invoice(client, "INV-3", approve=False)
    act(client, "controller")
    assert client.post(f"{GL}/unposted-documents/post", json={"source_event": "ap_invoice.approved", "source_id": pending["id"]}).status_code == 404
    assert client.post(f"{GL}/unposted-documents/post", json={"source_event": "stock.moved", "source_id": "x"}).status_code == 422


def test_an_unbalanced_document_is_refused(client, books, monkeypatch):
    start_posting(client, books, "ap")

    def broken(session, row):
        entry = posting.Entry(row.captured_by, row.invoice_date, "INR", "x", "Broken")
        entry.debit("purchases", "10.00")
        entry.credit("payable", "9.99")
        return entry
    monkeypatch.setitem(posting.EVENTS, "ap_invoice.approved", posting.Event("ap", "x", posting.SupplierInvoice, ("Approved",), "invoice_date", broken))
    row, refused = supplier_invoice(client)
    assert code(refused) == "journal_not_balanced" and invoice_status(client, row["id"]) == "Exception" and journals(client) == []


def test_other_organizations_are_separate(client, books):
    profile = start_posting(client, books, "ap")
    row, approved = supplier_invoice(client)
    ok(approved)
    act(client, "intruder", "org-b")
    assert all(a["active"] is None and a["pending"] is None for a in ok(client.get(f"{GL}/posting-accounts")))
    assert ok(client.get(f"{GL}/unposted-documents")) == []
    assert client.post(f"{GL}/posting-accounts/{profile['id']}/stop", json={"reason": "TEST DATA"}).status_code == 404
    assert client.post(f"{GL}/unposted-documents/post", json={"source_event": "ap_invoice.approved", "source_id": row["id"]}).status_code == 404
    assert code(client.post(f"{GL}/posting-accounts/ap", json={"start_date": START, "accounts": choices(books, "ap")}), 422) == "unknown_account"
    assert journals(client, org="org-b") == []
