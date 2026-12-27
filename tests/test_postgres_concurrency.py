"""Real PostgreSQL race tests for dispatch and parts inventory.

Set RUN_POSTGRES_TESTS=1 and DATABASE_URL to a disposable PostgreSQL database.
SQLite is deliberately not accepted as evidence for SELECT ... FOR UPDATE.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import Base
from app.models import AuditEvent, Customer, Part, PartUsage, Priority, Role, Technician, User, WorkOrder, WorkStatus
from app.security import get_db, issue_token


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_POSTGRES_TESTS") != "1" or not os.getenv("DATABASE_URL", "").startswith("postgresql"),
    reason="requires the dedicated PostgreSQL CI service",
)


def test_parallel_dispatch_cannot_double_book_one_technician():
    database_url = os.environ["DATABASE_URL"]
    engine = create_engine(database_url, pool_size=8, max_overflow=4, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    Base.metadata.create_all(engine)

    with Session.begin() as db:
        technician = Technician(name="Concurrency Technician", email=f"tech-{uuid4().hex[:8]}@example.test", skills=["hvac"])
        customer = Customer(name="Concurrency Customer", email=f"customer-{uuid4().hex[:8]}@example.test")
        dispatcher = User(email=f"dispatch-{uuid4().hex[:8]}@example.test", password_hash="not-used-by-this-test", role=Role.DISPATCHER)
        db.add_all([technician, customer, dispatcher])
        db.flush()
        first = WorkOrder(
            reference=f"FS-RACE-{uuid4().hex[:8]}", customer_id=customer.id,
            title="First competing job", description="", required_skills=["hvac"],
            priority=Priority.HIGH, status=WorkStatus.REQUESTED, version=1,
            completion_notes="", customer_signoff_name="",
        )
        second = WorkOrder(
            reference=f"FS-RACE-{uuid4().hex[:8]}", customer_id=customer.id,
            title="Second competing job", description="", required_skills=["hvac"],
            priority=Priority.HIGH, status=WorkStatus.REQUESTED, version=1,
            completion_notes="", customer_signoff_name="",
        )
        db.add_all([first, second])
        db.flush()
        technician_id, first_id, second_id = technician.id, first.id, second.id
        dispatcher_id = dispatcher.id
        token = issue_token(dispatcher)

    def override_db():
        with Session() as db:
            yield db

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_db
    start = datetime.now(timezone.utc) + timedelta(days=3)
    end = start + timedelta(hours=2)
    barrier = Barrier(2)
    headers = {"Authorization": f"Bearer {token}"}

    def dispatch(work_order_id: int):
        payload = {
            "technician_id": technician_id,
            "scheduled_start": start.isoformat(),
            "scheduled_end": end.isoformat(),
            "expected_version": 1,
        }
        barrier.wait(timeout=10)
        with TestClient(app) as client:
            return client.post(f"/api/work-orders/{work_order_id}/dispatch", headers=headers, json=payload)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(dispatch, [first_id, second_id]))

        assert sorted(response.status_code for response in responses) == [200, 409]
        with Session() as db:
            assigned = db.scalars(
                select(WorkOrder).where(
                    WorkOrder.technician_id == technician_id,
                    WorkOrder.status == WorkStatus.SCHEDULED,
                )
            ).all()
            assert len(assigned) == 1
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override
        with Session.begin() as db:
            db.query(WorkOrder).filter(WorkOrder.reference.like("FS-RACE-%")).delete(synchronize_session=False)
            db.query(AuditEvent).filter(AuditEvent.actor_user_id == dispatcher_id).delete(synchronize_session=False)
            db.query(User).filter(User.id == dispatcher_id).delete(synchronize_session=False)
            db.query(Customer).filter(Customer.email.like("customer-%@example.test")).delete(synchronize_session=False)
            db.query(Technician).filter(Technician.email.like("tech-%@example.test")).delete(synchronize_session=False)
        engine.dispose()


def test_parallel_part_consumption_cannot_drive_stock_negative():
    database_url = os.environ["DATABASE_URL"]
    engine = create_engine(database_url, pool_size=8, max_overflow=4, pool_pre_ping=True)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    Base.metadata.create_all(engine)

    with Session.begin() as db:
        technician = Technician(name="Parts Race Technician", email=f"parts-tech-{uuid4().hex[:8]}@example.test", skills=["hvac"])
        customer = Customer(name="Parts Race Customer", email=f"parts-customer-{uuid4().hex[:8]}@example.test")
        dispatcher = User(email=f"parts-dispatch-{uuid4().hex[:8]}@example.test", password_hash="not-used-by-this-test", role=Role.DISPATCHER)
        db.add_all([technician, customer, dispatcher])
        db.flush()
        order = WorkOrder(
            reference=f"FS-PART-RACE-{uuid4().hex[:8]}", customer_id=customer.id,
            title="Competing part consumption", description="", required_skills=["hvac"],
            priority=Priority.HIGH, status=WorkStatus.IN_PROGRESS, version=2,
            technician_id=technician.id,
        )
        part = Part(sku=f"RACE-{uuid4().hex[:8]}", name="Race Test Part", quantity_on_hand=3)
        db.add_all([order, part])
        db.flush()
        order_id, part_id, dispatcher_id = order.id, part.id, dispatcher.id
        part_sku = part.sku
        token = issue_token(dispatcher)

    def override_db():
        with Session() as db:
            yield db

    previous_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_db
    barrier = Barrier(2)
    headers = {"Authorization": f"Bearer {token}"}

    def consume():
        barrier.wait(timeout=10)
        with TestClient(app) as client:
            return client.post(
                f"/api/work-orders/{order_id}/parts",
                headers=headers,
                json={"part_id": part_id, "quantity": 2},
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: consume(), range(2)))

        assert sorted(response.status_code for response in responses) == [201, 409]
        with Session() as db:
            stock = db.scalar(select(Part.quantity_on_hand).where(Part.id == part_id))
            usages = db.query(PartUsage).filter_by(work_order_id=order_id, part_id=part_id).all()
            assert stock == 1
            assert sum(item.quantity for item in usages) == 2
            assert len(usages) == 1
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override
        with Session.begin() as db:
            db.query(WorkOrder).filter(WorkOrder.reference.like("FS-PART-RACE-%")).delete(synchronize_session=False)
            db.query(AuditEvent).filter(AuditEvent.actor_user_id == dispatcher_id).delete(synchronize_session=False)
            db.query(User).filter(User.id == dispatcher_id).delete(synchronize_session=False)
            db.query(Part).filter_by(sku=part_sku).delete(synchronize_session=False)
            db.query(Customer).filter(Customer.email.like("parts-customer-%@example.test")).delete(synchronize_session=False)
            db.query(Technician).filter(Technician.email.like("parts-tech-%@example.test")).delete(synchronize_session=False)
        engine.dispose()
