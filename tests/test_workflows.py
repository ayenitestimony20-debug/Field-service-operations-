from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.database import Base
from app.main import app
from app.models import Customer, Part, Role, Technician, User
from app.security import get_db, hash_password

TEST_ENGINE = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
TestSession = sessionmaker(bind=TEST_ENGINE, autoflush=False, expire_on_commit=False)


def override_db():
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def client():
    Base.metadata.drop_all(TEST_ENGINE)
    Base.metadata.create_all(TEST_ENGINE)
    app.dependency_overrides[get_db] = override_db
    with TestSession() as db:
        tech = Technician(name='Ada Technician', email='ada@example.com', skills=['hvac', 'electrical'])
        db.add(tech); db.flush()
        admin = User(email='admin@example.com', password_hash=hash_password('correct-horse-battery-staple'), role=Role.ADMIN)
        dispatcher = User(email='dispatch@example.com', password_hash=hash_password('correct-horse-battery-staple'), role=Role.DISPATCHER)
        technician_user = User(email='tech@example.com', password_hash=hash_password('correct-horse-battery-staple'), role=Role.TECHNICIAN, technician_id=tech.id)
        viewer = User(email='viewer@example.com', password_hash=hash_password('correct-horse-battery-staple'), role=Role.VIEWER)
        customer = Customer(name='Northwind Test Customer', email='ops@example.com')
        part = Part(sku='FILTER-01', name='Air Filter', quantity_on_hand=3)
        db.add_all([admin, dispatcher, technician_user, viewer, customer, part]); db.commit()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(TEST_ENGINE)


def token(client, email='admin@example.com', password='correct-horse-battery-staple'):
    r = client.post('/api/auth/login', json={'email': email, 'password': password})
    assert r.status_code == 200, r.text
    return r.json()['access_token']


def auth(token_value):
    return {'Authorization': f'Bearer {token_value}'}


def create_order(client, headers, *, skills=None, checklist=None):
    customer = client.get('/api/customers', headers=headers).json()[0]
    response = client.post('/api/work-orders', headers=headers, json={
        'customer_id': customer['id'], 'title': 'Repair climate controller',
        'description': 'Customer reports intermittent shutdown', 'required_skills': skills or ['hvac'],
        'priority': 'HIGH', 'checklist': checklist or ['Inspect unit', 'Run safety test']
    })
    assert response.status_code == 201, response.text
    return response.json()


def dispatch(client, headers, order, *, start=None):
    now = datetime.now(timezone.utc)
    start = start or now + timedelta(days=1)
    return client.post(f"/api/work-orders/{order['id']}/dispatch", headers=headers, json={
        'technician_id': 1, 'scheduled_start': start.isoformat(), 'scheduled_end': (start + timedelta(hours=2)).isoformat(), 'expected_version': order['version']
    })


def test_login_hashes_password_and_authenticates(client):
    response = client.post('/api/auth/login', json={'email': 'admin@example.com', 'password': 'correct-horse-battery-staple'})
    assert response.status_code == 200
    assert response.json()['token_type'] == 'bearer'
    assert response.json()['user']['role'] == 'ADMIN'
    assert client.get('/api/auth/me', headers=auth(response.json()['access_token'])).json()['email'] == 'admin@example.com'


def test_wrong_password_and_missing_token_are_rejected(client):
    assert client.post('/api/auth/login', json={'email': 'admin@example.com', 'password': 'wrong-password'}).status_code == 401
    assert client.get('/api/work-orders').status_code == 401


def test_role_based_access_prevents_viewer_writes(client):
    viewer = token(client, 'viewer@example.com')
    assert client.post('/api/customers', headers=auth(viewer), json={'name': 'Blocked'}).status_code == 403


def test_dispatch_checks_skill_match_and_schedule_overlap(client):
    admin = auth(token(client))
    first = create_order(client, admin)
    incompatible = create_order(client, admin, skills=['refrigeration'])
    assert dispatch(client, admin, incompatible).status_code == 422
    start = datetime.now(timezone.utc) + timedelta(days=2)
    assert dispatch(client, admin, first, start=start).status_code == 200
    second = create_order(client, admin)
    overlapping = dispatch(client, admin, second, start=start + timedelta(minutes=30))
    assert overlapping.status_code == 409
    assert 'overlapping' in overlapping.json()['detail']


def test_dispatch_uses_optimistic_version_to_reject_stale_write(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    stale = client.post(f"/api/work-orders/{order['id']}/dispatch", headers=admin, json={
        'technician_id': 1, 'scheduled_start': (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        'scheduled_end': (datetime.now(timezone.utc) + timedelta(days=1, hours=1)).isoformat(), 'expected_version': 99
    })
    assert stale.status_code == 409


def test_checklist_blocks_completion_until_required_items_are_done(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    scheduled = dispatch(client, admin, order)
    assert scheduled.status_code == 200
    started = client.post(f"/api/work-orders/{order['id']}/start", headers=admin)
    assert started.status_code == 200
    incomplete = client.post(f"/api/work-orders/{order['id']}/complete", headers=admin, json={
        'customer_signoff_name': 'Morgan Customer', 'completion_notes': 'done', 'expected_version': started.json()['version']
    })
    assert incomplete.status_code == 409
    detail = client.get(f"/api/work-orders/{order['id']}", headers=admin).json()
    version = started.json()['version']
    for item in detail['checklist']:
        result = client.patch(f"/api/work-orders/{order['id']}/checklist/{item['id']}", headers=admin, json={'completed': True})
        assert result.status_code == 200
        version = result.json()['work_order_version']
    complete = client.post(f"/api/work-orders/{order['id']}/complete", headers=admin, json={
        'customer_signoff_name': 'Morgan Customer', 'completion_notes': 'Safety test passed', 'expected_version': version
    })
    assert complete.status_code == 200, complete.text
    assert complete.json()['status'] == 'COMPLETED'
    assert complete.json()['customer_signoff_name'] == 'Morgan Customer'
    events = client.get('/api/audit-events', headers=admin).json()
    assert any(event['action'] == 'completed' for event in events)


def test_parts_stock_cannot_become_negative(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    assert dispatch(client, admin, order).status_code == 200
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=admin).status_code == 200
    detail = client.get(f"/api/work-orders/{order['id']}", headers=admin)
    with TestSession() as db:
        part_id = db.query(Part).filter_by(sku='FILTER-01').one().id
    too_many = client.post(f"/api/work-orders/{order['id']}/parts", headers=admin, json={'part_id': part_id, 'quantity': 4})
    assert too_many.status_code == 409
    valid = client.post(f"/api/work-orders/{order['id']}/parts", headers=admin, json={'part_id': part_id, 'quantity': 2})
    assert valid.status_code == 201
    assert valid.json()['remaining'] == 1


def test_technician_cannot_read_another_technicians_work_order(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    assert dispatch(client, admin, order).status_code == 200
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=admin).status_code == 200
    order_detail = client.get(f"/api/work-orders/{order['id']}", headers=admin).json()
    tech = auth(token(client, 'tech@example.com'))
    assert client.get(f"/api/work-orders/{order['id']}", headers=tech).status_code == 200
    with TestSession() as db:
        other = Technician(name='Grace Other', email='grace@example.com', skills=['hvac'])
        db.add(other); db.flush()
        second_user = User(email='grace@example.com', password_hash=hash_password('another-correct-horse-staple'), role=Role.TECHNICIAN, technician_id=other.id)
        db.add(second_user); db.commit()
    other_token = token(client, 'grace@example.com', 'another-correct-horse-staple')
    other_headers = auth(other_token)
    assert client.get(f"/api/work-orders/{order['id']}", headers=other_headers).status_code == 403
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=other_headers).status_code == 403
    checklist_id = order_detail['checklist'][0]['id']
    assert client.patch(f"/api/work-orders/{order['id']}/checklist/{checklist_id}", headers=other_headers, json={'completed': True}).status_code == 403
    assert client.post(f"/api/work-orders/{order['id']}/block?reason=wrong-technician", headers=other_headers).status_code == 403


@pytest.mark.parametrize('action', ['checklist', 'block'])
def test_viewer_cannot_mutate_work_order_execution_state(client, action):
    admin = auth(token(client))
    order = create_order(client, admin)
    assert dispatch(client, admin, order).status_code == 200
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=admin).status_code == 200
    detail = client.get(f"/api/work-orders/{order['id']}", headers=admin).json()
    viewer = auth(token(client, 'viewer@example.com'))
    if action == 'checklist':
        item_id = detail['checklist'][0]['id']
        response = client.patch(f"/api/work-orders/{order['id']}/checklist/{item_id}", headers=viewer, json={'completed': True})
    else:
        response = client.post(f"/api/work-orders/{order['id']}/block?reason=viewer-attempt", headers=viewer)
    assert response.status_code == 403


def test_dispatch_requires_timezone_aware_schedule(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    naive = client.post(f"/api/work-orders/{order['id']}/dispatch", headers=admin, json={
        'technician_id': 1, 'scheduled_start': (datetime.now() + timedelta(days=1)).isoformat(),
        'scheduled_end': (datetime.now() + timedelta(days=1, hours=1)).isoformat(), 'expected_version': order['version']
    })
    assert naive.status_code == 422


def test_cancel_releases_technician_schedule_and_is_audited(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    assert dispatch(client, admin, order).status_code == 200
    cancelled = client.post(f"/api/work-orders/{order['id']}/cancel?reason=Customer%20rescheduled", headers=admin)
    assert cancelled.status_code == 200
    assert cancelled.json()['status'] == 'CANCELLED'
    assert cancelled.json()['technician_id'] is None
    events = client.get('/api/audit-events', headers=admin).json()
    assert any(event['action'] == 'cancelled' for event in events)


def test_sla_report_identifies_overdue_open_orders(client):
    admin = auth(token(client))
    customer = client.get('/api/customers', headers=admin).json()[0]
    order = client.post('/api/work-orders', headers=admin, json={
        'customer_id': customer['id'], 'title': 'Overdue service call', 'sla_due_at': (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    }).json()
    report = client.get('/api/reports/sla', headers=admin).json()
    assert report['overdue'] == 1
    assert report['items'][0]['work_order_id'] == order['id']
    assert report['items'][0]['sla_state'] == 'OVERDUE'


def test_technician_customer_directory_is_limited_to_assigned_work(client):
    admin = auth(token(client))
    assigned_order = create_order(client, admin)
    unrelated = client.post('/api/customers', headers=admin, json={
        'name': 'Confidential Unrelated Customer', 'email': 'private@example.com'
    })
    assert unrelated.status_code == 201
    assert dispatch(client, admin, assigned_order).status_code == 200

    technician = auth(token(client, 'tech@example.com'))
    visible = client.get('/api/customers', headers=technician)
    assert visible.status_code == 200
    visible_ids = {customer['id'] for customer in visible.json()}
    assert assigned_order['customer_id'] in visible_ids
    assert unrelated.json()['id'] not in visible_ids


def test_technician_directory_does_not_disclose_other_technicians(client):
    technician = auth(token(client, 'tech@example.com'))
    response = client.get('/api/technicians', headers=technician)
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]['email'] == 'ada@example.com'


def test_viewer_cannot_enumerate_technician_directory(client):
    viewer = auth(token(client, 'viewer@example.com'))
    assert client.get('/api/technicians', headers=viewer).status_code == 403


def test_invalid_bearer_token_is_rejected(client):
    response = client.get('/api/auth/me', headers={'Authorization': 'Bearer not-a-valid-jwt'})
    assert response.status_code == 401


def test_viewer_cannot_read_audit_events(client):
    viewer = token(client, 'viewer@example.com')
    response = client.get('/api/audit-events', headers=auth(viewer))
    assert response.status_code == 403


def test_technician_without_linked_profile_cannot_access_unassigned_work(client):
    admin = auth(token(client))
    order = create_order(client, admin, checklist=['Inspect safely'])
    with TestSession() as db:
        orphan = User(
            email='orphan-tech@example.com',
            password_hash=hash_password('orphan-tech-password-2026'),
            role=Role.TECHNICIAN,
            technician_id=None,
        )
        db.add(orphan)
        db.commit()

    orphan_headers = auth(token(client, 'orphan-tech@example.com', 'orphan-tech-password-2026'))
    assert client.get('/api/customers', headers=orphan_headers).status_code == 403
    assert client.get('/api/work-orders', headers=orphan_headers).status_code == 403
    assert client.get(f"/api/work-orders/{order['id']}", headers=orphan_headers).status_code == 403
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=orphan_headers).status_code == 403
    item_id = client.get(f"/api/work-orders/{order['id']}", headers=admin).json()['checklist'][0]['id']
    assert client.patch(
        f"/api/work-orders/{order['id']}/checklist/{item_id}",
        headers=orphan_headers,
        json={'completed': True},
    ).status_code == 403
    assert client.post(
        f"/api/work-orders/{order['id']}/parts",
        headers=orphan_headers,
        json={'part_id': 1, 'quantity': 1},
    ).status_code == 403
    assert client.post(f"/api/work-orders/{order['id']}/block?reason=not-assigned", headers=orphan_headers).status_code == 403
    assert client.post(
        f"/api/work-orders/{order['id']}/complete",
        headers=orphan_headers,
        json={'customer_signoff_name': 'Not Assigned', 'completion_notes': '', 'expected_version': order['version']},
    ).status_code == 403


def test_repeated_part_usage_is_recorded_without_unique_constraint_failure(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    assert dispatch(client, admin, order).status_code == 200
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=admin).status_code == 200
    first = client.post(f"/api/work-orders/{order['id']}/parts", headers=admin, json={'part_id': 1, 'quantity': 1})
    second = client.post(f"/api/work-orders/{order['id']}/parts", headers=admin, json={'part_id': 1, 'quantity': 2})
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert second.json()['remaining'] == 0
    detail = client.get(f"/api/work-orders/{order['id']}", headers=admin).json()
    usages = [entry for entry in detail['parts'] if entry['part_id'] == 1]
    assert sorted(entry['quantity'] for entry in usages) == [1, 2]


def test_blocked_work_order_can_be_resumed_by_assigned_technician(client):
    admin = auth(token(client))
    order = create_order(client, admin)
    assert dispatch(client, admin, order).status_code == 200
    technician = auth(token(client, 'tech@example.com'))
    assert client.post(f"/api/work-orders/{order['id']}/start", headers=technician).status_code == 200
    blocked = client.post(f"/api/work-orders/{order['id']}/block?reason=Waiting%20for%20part", headers=technician)
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()['status'] == 'BLOCKED'
    resumed = client.post(f"/api/work-orders/{order['id']}/resume", headers=technician)
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()['status'] == 'IN_PROGRESS'
    events = client.get('/api/audit-events', headers=admin).json()
    assert any(event['action'] == 'resumed' for event in events)
