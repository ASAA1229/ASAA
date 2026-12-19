"""General ledger: chart of accounts, periods, balanced journals, maker-checker posting, immutability, reversal, period close,
trial balance, account ledger, financial statements, tenant isolation and audit. All rows are TEST DATA."""
from decimal import Decimal

import pytest
from sqlalchemy import select

from asaa_ap.database import get_db
from asaa_ap.main import app
from asaa_ap.models import AuditEvent
from asaa_ap.security import Principal, get_principal

MAKER = {"gl:account:read", "gl:account:write", "gl:period:read", "gl:period:write", "gl:journal:read", "gl:journal:write", "gl:report:read"}
CHECKER = {"gl:journal:read", "gl:journal:post", "gl:journal:reverse", "gl:period:read", "gl:period:close", "gl:period:reopen", "gl:report:read"}
BASE = "/api/v1/gl"


def as_p(client, subject, perms, org="org-a"):
    client.app.dependency_overrides[get_principal] = lambda: Principal(subject, org, frozenset(perms))


@pytest.fixture
def gl(client):
    as_p(client, "maker", MAKER)
    accounts = {}
    for code, name, kind in [("1000", "Cash", "asset"), ("1100", "Receivables", "asset"), ("2000", "Payables", "liability"),
                             ("3000", "Owner capital", "equity"), ("4000", "Service revenue", "income"), ("5000", "Rent expense", "expense")]:
        r = client.post(f"{BASE}/accounts", json={"code": code, "name": f"TEST DATA {name}", "account_type": kind})
        assert r.status_code == 201, r.text
        accounts[code] = r.json()["id"]
    assert client.post(f"{BASE}/periods", json={"code": "2026-12", "start_date": "2026-12-01", "end_date": "2026-12-31"}).status_code == 201
    return accounts


def journal(client, a, lines, entry_date="2026-12-05", currency="INR", **extra):
    body = {"entry_date": entry_date, "currency": currency, "description": "TEST DATA journal",
            "lines": [{"account_id": a[code], "debit": dr, "credit": cr} for code, dr, cr in lines], **extra}
    return client.post(f"{BASE}/journals", json=body)


def post(client, journal_id):
    as_p(client, "checker", CHECKER)
    r = client.post(f"{BASE}/journals/{journal_id}/post")
    as_p(client, "maker", MAKER)
    return r


def test_balanced_journal_posts_by_a_second_person_and_shows_in_trial_balance(client, gl):
    j = journal(client, gl, [("1000", "1000.00", "0"), ("3000", "0", "1000.00")])
    assert j.status_code == 201 and j.json()["status"] == "Draft" and j.json()["total"] == "1000.00"
    assert client.post(f"{BASE}/journals/{j.json()['id']}/post").status_code == 403  # maker lacks gl:journal:post
    as_p(client, "maker", MAKER | CHECKER)
    assert client.post(f"{BASE}/journals/{j.json()['id']}/post").status_code == 403  # maker-checker: maker cannot post own journal
    as_p(client, "maker", MAKER)
    posted = post(client, j.json()["id"])
    assert posted.status_code == 200 and posted.json()["status"] == "Posted" and posted.json()["posted_by"] == "checker"
    tb = client.get(f"{BASE}/trial-balance", params={"as_of": "2026-12-31"}).json()["currencies"]
    assert len(tb) == 1 and tb[0]["currency"] == "INR" and tb[0]["balanced"] and tb[0]["total_debit"] == "1000.00"
    rows = {r["code"]: r for r in tb[0]["accounts"]}
    assert rows["1000"]["balance_debit"] == "1000.00" and rows["3000"]["balance_credit"] == "1000.00"


@pytest.mark.parametrize("lines,reason", [
    ([("1000", "100.00", "0"), ("3000", "0", "99.99")], "unbalanced"),
    ([("1000", "100.00", "0")], "single line"),
    ([("1000", "100.00", "100.00"), ("3000", "0", "0")], "both sides / zero line"),
    ([("1000", "-5.00", "0"), ("3000", "0", "-5.00")], "negative"),
    ([("1000", "1.001", "0"), ("3000", "0", "1.001")], "three decimals"),
])
def test_invalid_journals_are_rejected(client, gl, lines, reason):
    assert journal(client, gl, lines).status_code == 422, reason


def test_draft_journal_is_not_in_reports_and_posting_needs_an_open_period(client, gl):
    j = journal(client, gl, [("5000", "250.00", "0"), ("1000", "0", "250.00")]).json()
    assert client.get(f"{BASE}/trial-balance").json()["currencies"] == []
    outside = journal(client, gl, [("5000", "10.00", "0"), ("1000", "0", "10.00")], entry_date="2027-01-03").json()
    r = post(client, outside["id"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_period"
    assert post(client, j["id"]).status_code == 200


def test_posted_journal_is_immutable_and_reversal_is_maker_checked(client, gl):
    j = journal(client, gl, [("5000", "300.00", "0"), ("2000", "0", "300.00")]).json()
    post(client, j["id"])
    edit = client.put(f"{BASE}/journals/{j['id']}", json={"entry_date": "2026-12-05", "currency": "INR", "description": "x",
                                                         "lines": [{"account_id": gl["5000"], "debit": "1.00"}, {"account_id": gl["2000"], "credit": "1.00"}]})
    assert edit.status_code == 409 and edit.json()["detail"]["code"] == "journal_not_draft"
    assert client.post(f"{BASE}/journals/{j['id']}/cancel").status_code == 409
    as_p(client, "checker", CHECKER)
    rev = client.post(f"{BASE}/journals/{j['id']}/reverse", json={}).json()
    assert rev["status"] == "Draft" and rev["reversal_of_id"] == j["id"] and rev["source_type"] == "reversal"
    assert rev["lines"][0]["credit"] == "300.00" and rev["lines"][1]["debit"] == "300.00"
    assert client.post(f"{BASE}/journals/{j['id']}/reverse", json={}).status_code == 409  # one open reversal at a time
    assert client.post(f"{BASE}/journals/{rev['id']}/post").status_code == 403  # reversal maker cannot post it
    as_p(client, "controller", CHECKER)
    assert client.post(f"{BASE}/journals/{rev['id']}/post").status_code == 200
    assert client.get(f"{BASE}/journals/{j['id']}").json()["reversed_by_id"] == rev["id"]
    assert client.post(f"{BASE}/journals/{rev['id']}/reverse", json={}).status_code == 409  # a reversal is not reversed again
    tb = client.get(f"{BASE}/trial-balance").json()["currencies"][0]
    assert all(r["balance_debit"] == "0.00" and r["balance_credit"] == "0.00" for r in tb["accounts"]) and tb["balanced"]


def test_draft_edit_by_maker_and_cancel(client, gl):
    j = journal(client, gl, [("1000", "50.00", "0"), ("4000", "0", "50.00")]).json()
    body = {"entry_date": "2026-12-06", "currency": "INR", "description": "TEST DATA edited",
            "lines": [{"account_id": gl["1100"], "debit": "75.00"}, {"account_id": gl["4000"], "credit": "75.00"}]}
    as_p(client, "other", MAKER)
    assert client.put(f"{BASE}/journals/{j['id']}", json=body).status_code == 403
    as_p(client, "maker", MAKER)
    edited = client.put(f"{BASE}/journals/{j['id']}", json=body).json()
    assert edited["total"] == "75.00" and [l["account_id"] for l in edited["lines"]] == [gl["1100"], gl["4000"]]
    assert client.post(f"{BASE}/journals/{j['id']}/cancel").json()["status"] == "Cancelled"
    assert post(client, j["id"]).status_code == 409


def test_period_close_blocks_drafts_and_postings_and_reopen_needs_reason(client, gl):
    periods = client.get(f"{BASE}/periods").json()
    pid = periods[0]["id"]
    j = journal(client, gl, [("1000", "10.00", "0"), ("4000", "0", "10.00")]).json()
    as_p(client, "checker", CHECKER)
    r = client.post(f"{BASE}/periods/{pid}/close")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "draft_journals_in_period"
    assert client.post(f"{BASE}/journals/{j['id']}/post").status_code == 200
    assert client.post(f"{BASE}/periods/{pid}/close").json()["status"] == "Closed"
    as_p(client, "maker", MAKER)
    late = journal(client, gl, [("1000", "5.00", "0"), ("4000", "0", "5.00")]).json()
    assert post(client, late["id"]).json()["detail"]["code"] == "period_closed"
    as_p(client, "checker", CHECKER)
    assert client.post(f"{BASE}/periods/{pid}/reopen", json={}).status_code == 422
    assert client.post(f"{BASE}/periods/{pid}/reopen", json={"reason": "TEST DATA audit adjustment"}).json()["status"] == "Open"
    assert client.post(f"{BASE}/journals/{late['id']}/post").status_code == 200


def test_overlapping_period_and_duplicate_codes_are_refused(client, gl):
    assert client.post(f"{BASE}/periods", json={"code": "X", "start_date": "2026-12-15", "end_date": "2027-01-15"}).json()["detail"]["code"] == "period_overlap"
    assert client.post(f"{BASE}/periods", json={"code": "2026-12", "start_date": "2027-02-01", "end_date": "2027-02-28"}).status_code == 409
    assert client.post(f"{BASE}/accounts", json={"code": "1000", "name": "dup", "account_type": "asset"}).status_code == 409


def test_header_accounts_and_inactive_accounts_take_no_postings(client, gl):
    header = client.post(f"{BASE}/accounts", json={"code": "1", "name": "TEST DATA Assets", "account_type": "asset", "is_postable": False}).json()
    child = client.post(f"{BASE}/accounts", json={"code": "1200", "name": "TEST DATA Bank", "account_type": "asset", "parent_id": header["id"]})
    assert child.status_code == 201
    bad_parent = client.post(f"{BASE}/accounts", json={"code": "1300", "name": "x", "account_type": "asset", "parent_id": gl["1000"]})
    assert bad_parent.json()["detail"]["code"] == "parent_must_be_header"
    gl["1"] = header["id"]
    r = journal(client, gl, [("1", "1.00", "0"), ("3000", "0", "1.00")])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "account_not_postable"
    j = journal(client, gl, [("1000", "1.00", "0"), ("3000", "0", "1.00")]).json()
    assert client.patch(f"{BASE}/accounts/{gl['1000']}", json={"is_active": False}).json()["is_active"] is False
    assert post(client, j["id"]).json()["detail"]["code"] == "account_not_postable"
    assert gl["1000"] not in {a["id"] for a in client.get(f"{BASE}/accounts").json()}
    assert gl["1000"] in {a["id"] for a in client.get(f"{BASE}/accounts", params={"include_inactive": True}).json()}


def test_account_with_postings_cannot_become_a_header(client, gl):
    post(client, journal(client, gl, [("1000", "1.00", "0"), ("3000", "0", "1.00")]).json()["id"])
    assert client.patch(f"{BASE}/accounts/{gl['1000']}", json={"is_postable": False}).json()["detail"]["code"] == "account_has_postings"


def test_idempotency_key_returns_the_same_journal(client, gl):
    a = journal(client, gl, [("1000", "9.00", "0"), ("3000", "0", "9.00")], idempotency_key="k-1").json()
    b = journal(client, gl, [("1000", "9.00", "0"), ("3000", "0", "9.00")], idempotency_key="k-1").json()
    assert a["id"] == b["id"] and len(client.get(f"{BASE}/journals").json()) == 1


def test_account_ledger_running_balance_and_financial_statements(client, gl):
    for lines, day in [([("1000", "10000.00", "0"), ("3000", "0", "10000.00")], "2026-12-01"),
                       ([("1100", "4000.00", "0"), ("4000", "0", "4000.00")], "2026-12-10"),
                       ([("1000", "2500.00", "0"), ("1100", "0", "2500.00")], "2026-12-15"),
                       ([("5000", "1500.00", "0"), ("2000", "0", "1500.00")], "2026-12-20"),
                       ([("2000", "1500.00", "0"), ("1000", "0", "1500.00")], "2026-12-25")]:
        assert post(client, journal(client, gl, lines, entry_date=day).json()["id"]).status_code == 200
    ledger = client.get(f"{BASE}/accounts/{gl['1000']}/ledger", params={"currency": "INR", "from_date": "2026-12-10"}).json()
    assert ledger["opening_balance"] == "10000.00" and [e["balance"] for e in ledger["entries"]] == ["12500.00", "11000.00"]
    assert ledger["closing_balance"] == "11000.00"
    fs = client.get(f"{BASE}/financial-statements", params={"currency": "INR", "from_date": "2026-12-01", "to_date": "2026-12-31"}).json()
    inc = fs["income_statement"]
    assert (inc["total_income"], inc["total_expenses"], inc["net_income"]) == ("4000.00", "1500.00", "2500.00")
    bs = fs["balance_sheet"]
    assert bs["total_assets"] == "12500.00" and bs["total_liabilities"] == "0.00" and bs["accumulated_earnings"] == "2500.00"
    assert bs["total_equity"] == "12500.00" and bs["balanced"] is True


def test_currencies_are_reported_separately(client, gl):
    post(client, journal(client, gl, [("1000", "10.00", "0"), ("3000", "0", "10.00")]).json()["id"])
    post(client, journal(client, gl, [("1000", "7.00", "0"), ("3000", "0", "7.00")], currency="USD").json()["id"])
    tb = client.get(f"{BASE}/trial-balance").json()["currencies"]
    assert [(c["currency"], c["total_debit"]) for c in tb] == [("INR", "10.00"), ("USD", "7.00")]
    assert client.get(f"{BASE}/trial-balance", params={"currency": "USD"}).json()["currencies"][0]["total_debit"] == "7.00"


def test_other_organization_cannot_see_or_use_accounts_or_journals(client, gl):
    j = journal(client, gl, [("1000", "10.00", "0"), ("3000", "0", "10.00")]).json()
    as_p(client, "intruder", MAKER | CHECKER, org="org-b")
    assert client.get(f"{BASE}/accounts").json() == []
    assert client.get(f"{BASE}/journals/{j['id']}").status_code == 404
    assert client.post(f"{BASE}/journals/{j['id']}/post").status_code == 404
    r = journal(client, gl, [("1000", "1.00", "0"), ("3000", "0", "1.00")])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unknown_account"


def test_read_only_principal_cannot_write(client, gl):
    as_p(client, "viewer", {"gl:account:read", "gl:journal:read", "gl:report:read"})
    assert client.post(f"{BASE}/accounts", json={"code": "9", "name": "x", "account_type": "asset"}).status_code == 403
    assert journal(client, gl, [("1000", "1.00", "0"), ("3000", "0", "1.00")]).status_code == 403
    assert client.post(f"{BASE}/periods", json={"code": "P", "start_date": "2027-01-01", "end_date": "2027-01-31"}).status_code == 403


def test_every_ledger_mutation_is_audited(client, gl):
    j = journal(client, gl, [("1000", "10.00", "0"), ("3000", "0", "10.00")]).json()
    post(client, j["id"])
    as_p(client, "checker", CHECKER)
    client.post(f"{BASE}/journals/{j['id']}/reverse", json={})
    db = next(app.dependency_overrides[get_db]())
    actions = {e.action for e in db.scalars(select(AuditEvent)).all()}
    assert {"gl_account.created", "gl_period.created", "gl_journal.created", "gl_journal.posted", "gl_journal.reversal_created"} <= actions


def test_balance_invariant_holds_over_many_postings(client, gl):
    amounts = [Decimal("0.01"), Decimal("1234567.89"), Decimal("33.33"), Decimal("66.67"), Decimal("999999999.99")]
    for i, amount in enumerate(amounts):
        dr, cr = ["1000", "1100", "5000", "2000", "1000"][i], ["3000", "4000", "1000", "1100", "2000"][i]
        assert post(client, journal(client, gl, [(dr, str(amount), "0"), (cr, "0", str(amount))]).json()["id"]).status_code == 200
    tb = client.get(f"{BASE}/trial-balance").json()["currencies"][0]
    assert tb["balanced"] and Decimal(tb["total_debit"]) == sum(amounts)
