"""Two people act at the same moment: PostgreSQL keeps one journal per document, and a period cannot close while a posting into it is under way.
Needs ASAA_AP_POSTGRES_TEST_URL with the migrations applied. Rows are TEST DATA."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from asaa_ap.database import SessionLocal
from asaa_ap.models import Supplier
from asaa_ap.security import Principal
from asaa_ledger.api import _open_period_for
from asaa_ledger.models import GLAccount, GLJournal, GLPeriod, GLPostingAccount, GLPostingProfile
from asaa_ledger.posting import post_document
from asaa_payables.models import SupplierInvoice

pytestmark = pytest.mark.skipif(not os.getenv("ASAA_AP_POSTGRES_TEST_URL"), reason="requires ASAA_AP_POSTGRES_TEST_URL")
DAY = date(2026, 1, 15)


@pytest.fixture
def books():
    org = f"pg-posting-{uuid4().hex[:10]}"
    with SessionLocal() as db:
        accounts = {key: GLAccount(organization_id=org, code=key, name="TEST DATA", account_type=kind, created_by="a")
                    for key, kind in (("payable", "liability"), ("purchases", "expense"), ("bank", "asset"))}
        supplier = Supplier(organization_id=org, legal_name="TEST DATA Supplier", normalized_legal_name="test data supplier", created_by="a", updated_by="a")
        db.add_all([*accounts.values(), supplier, GLPeriod(organization_id=org, code="2026", start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), status="Open", created_by="a")])
        db.flush()
        invoice = SupplierInvoice(organization_id=org, supplier_id=supplier.id, invoice_number="INV-1", currency="INR", invoice_date=DAY, due_date=DAY, tax_total=Decimal("0"),
                                  total=Decimal("10.00"), status="Approved", captured_by="clerk")
        profile = GLPostingProfile(organization_id=org, area="ap", start_date=date(2026, 1, 1), status="Approved", created_by="a",
                                   accounts=[GLPostingAccount(organization_id=org, key=key, detail="", account_id=a.id) for key, a in accounts.items()])
        db.add_all([invoice, profile])
        db.commit()
        return org, invoice.id


def test_simultaneous_posting_of_one_document_leaves_one_journal(books):
    org, invoice_id = books
    together = Barrier(2)

    def post(subject):
        with SessionLocal() as db:
            row = db.get(SupplierInvoice, invoice_id)  # deliberately without a row lock: the unique index alone has to hold
            together.wait(timeout=20)
            try:
                post_document(db, Principal(subject, org, frozenset()), "ap_invoice.approved", row, None)
                db.commit()
                return "posted"
            except HTTPException as exc:
                return exc.detail["code"]

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(post, ["boss-1", "boss-2"])) == ["already_posted", "posted"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(GLJournal).where(GLJournal.organization_id == org)) == 1


def test_a_period_cannot_close_during_a_posting_and_postings_do_not_block_each_other(books):
    org, _ = books
    with SessionLocal() as posting, SessionLocal() as other, SessionLocal() as closing:
        period = _open_period_for(posting, org, DAY)
        assert _open_period_for(other, org, DAY).id == period.id
        with pytest.raises(OperationalError):
            closing.scalar(select(GLPeriod).where(GLPeriod.id == period.id).with_for_update(nowait=True))
