from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from sqlalchemy import select, and_, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from .config import get_settings
from .database import Base, engine
from .models import (Asset, AuditEvent, ChecklistItem, Customer, Part, PartUsage, Priority, Role, Technician, User, WorkOrder, WorkStatus, utcnow)
from .schemas import (AssetIn, ChecklistIn, CompleteIn, CustomerIn, DispatchIn, LoginIn, PartUseIn, TechnicianIn, TokenOut, WorkOrderIn, WorkOrderOut)
from .security import current_user, get_db, hash_password, issue_token, require_roles, verify_password


def audit(db: Session, actor: User | None, entity: str, entity_id: int | str, action: str, details: dict | None = None):
    db.add(AuditEvent(actor_user_id=actor.id if actor else None, entity_type=entity, entity_id=str(entity_id), action=action, details=details or {}))


def aware(dt: datetime | None):
    if dt is None: return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def require_assigned_technician(row: WorkOrder, actor: User) -> None:
    """Deny technicians without a linked profile and enforce assignment scope."""
    if actor.role == Role.TECHNICIAN and (
        actor.technician_id is None or row.technician_id != actor.technician_id
    ):
        raise HTTPException(403, 'Work order is not assigned to you')


@asynccontextmanager
async def lifespan(_app):
    yield


app = FastAPI(title='Field Service Operations', version='1.0.0', description='A field-service work-order, dispatch, parts and sign-off platform.', lifespan=lifespan)
settings = get_settings()
app.add_middleware(CORSMiddleware, allow_origins=[x.strip() for x in settings.cors_origins.split(',') if x.strip()], allow_credentials=False, allow_methods=['GET', 'POST', 'PATCH'], allow_headers=['Authorization', 'Content-Type'])


@app.get('/health')
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {'status': 'ok', 'service': 'field-service-operations'}


@app.post('/api/auth/login', response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user is None or not user.active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Invalid email or password')
    return {'access_token': issue_token(user), 'user': user}


@app.get('/api/auth/me')
def me(user: User = Depends(current_user)):
    return {'id': user.id, 'email': user.email, 'role': user.role.value}


@app.post('/api/customers', status_code=201)
def create_customer(data: CustomerIn, db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    row = Customer(**data.model_dump())
    db.add(row); db.flush(); audit(db, actor, 'customer', row.id, 'created'); db.commit(); db.refresh(row)
    return {'id': row.id, 'name': row.name, 'email': row.email, 'phone': row.phone, 'address': row.address}


@app.get('/api/customers')
def list_customers(db: Session = Depends(get_db), actor: User = Depends(current_user)):
    # A technician only needs customer records related to work assigned to them.
    # Returning the full customer directory to every authenticated account would
    # expose unrelated customer names and email addresses across the workforce.
    stmt = select(Customer).order_by(Customer.name)
    if actor.role == Role.TECHNICIAN:
        if actor.technician_id is None:
            raise HTTPException(403, 'Technician account has no linked technician profile')
        stmt = (
            select(Customer)
            .join(WorkOrder, WorkOrder.customer_id == Customer.id)
            .where(WorkOrder.technician_id == actor.technician_id)
            .distinct()
            .order_by(Customer.name)
        )
    return [{'id': c.id, 'name': c.name, 'email': c.email} for c in db.scalars(stmt).all()]


@app.post('/api/technicians', status_code=201)
def create_technician(data: TechnicianIn, db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    row = Technician(name=data.name, email=data.email.lower(), skills=data.skills)
    db.add(row)
    try:
        db.flush()
        audit(db, actor, 'technician', row.id, 'created', {'skills': row.skills})
        db.commit(); db.refresh(row)
    except IntegrityError:
        db.rollback(); raise HTTPException(409, 'Technician email already exists')
    return {'id': row.id, 'name': row.name, 'email': row.email, 'skills': row.skills}


@app.get('/api/technicians')
def list_technicians(db: Session = Depends(get_db), actor: User = Depends(current_user)):
    if actor.role in (Role.ADMIN, Role.DISPATCHER):
        stmt = select(Technician).where(Technician.active.is_(True)).order_by(Technician.name)
    elif actor.role == Role.TECHNICIAN and actor.technician_id is not None:
        stmt = select(Technician).where(Technician.id == actor.technician_id, Technician.active.is_(True))
    else:
        raise HTTPException(403, 'Role cannot access the technician directory')
    return [{'id': t.id, 'name': t.name, 'email': t.email, 'skills': t.skills, 'active': t.active} for t in db.scalars(stmt).all()]


@app.post('/api/assets', status_code=201)
def create_asset(data: AssetIn, db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    if db.get(Customer, data.customer_id) is None: raise HTTPException(404, 'Customer not found')
    row = Asset(**data.model_dump()); db.add(row)
    try:
        db.flush(); audit(db, actor, 'asset', row.id, 'created'); db.commit(); db.refresh(row)
    except IntegrityError:
        db.rollback(); raise HTTPException(409, 'Asset serial number already exists')
    return {'id': row.id, 'customer_id': row.customer_id, 'label': row.label, 'serial_number': row.serial_number, 'asset_type': row.asset_type}


@app.post('/api/work-orders', response_model=WorkOrderOut, status_code=201)
def create_work_order(data: WorkOrderIn, db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    if db.get(Customer, data.customer_id) is None: raise HTTPException(404, 'Customer not found')
    if data.asset_id is not None:
        asset = db.get(Asset, data.asset_id)
        if asset is None or asset.customer_id != data.customer_id: raise HTTPException(422, 'Asset must belong to the selected customer')
    ref = f'FS-{datetime.now(timezone.utc):%y%m%d}-{uuid4().hex[:6].upper()}'
    row = WorkOrder(reference=ref, **data.model_dump(exclude={'checklist'}))
    row.checklist = [ChecklistItem(label=label.strip()) for label in data.checklist if label.strip()]
    db.add(row); db.flush(); audit(db, actor, 'work_order', row.id, 'created', {'reference': ref}); db.commit(); db.refresh(row)
    return row


@app.get('/api/work-orders', response_model=list[WorkOrderOut])
def list_work_orders(status_filter: WorkStatus | None = Query(default=None, alias='status'), db: Session = Depends(get_db), actor: User = Depends(current_user)):
    stmt = select(WorkOrder).order_by(WorkOrder.created_at.desc())
    if status_filter: stmt = stmt.where(WorkOrder.status == status_filter)
    if actor.role == Role.TECHNICIAN:
        if actor.technician_id is None:
            raise HTTPException(403, 'Technician account has no linked technician profile')
        stmt = stmt.where(WorkOrder.technician_id == actor.technician_id)
    return db.scalars(stmt).all()


@app.get('/api/work-orders/{work_order_id}')
def work_order_detail(work_order_id: int, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    row = db.scalar(select(WorkOrder).options(joinedload(WorkOrder.checklist), joinedload(WorkOrder.parts).joinedload(PartUsage.part)).where(WorkOrder.id == work_order_id))
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    return {'work_order': WorkOrderOut.model_validate(row), 'checklist': [{'id': x.id, 'label': x.label, 'required': x.required, 'completed': x.completed} for x in row.checklist], 'parts': [{'part_id': x.part_id, 'sku': x.part.sku, 'name': x.part.name, 'quantity': x.quantity} for x in row.parts]}


@app.get('/api/technicians/recommendations/{work_order_id}')
def recommend_technicians(work_order_id: int, db: Session = Depends(get_db), _: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    order = db.get(WorkOrder, work_order_id)
    if order is None: raise HTTPException(404, 'Work order not found')
    techs = db.scalars(select(Technician).where(Technician.active.is_(True))).all()
    recommendations = []
    for tech in techs:
        matched = sorted(set(order.required_skills) & set(tech.skills))
        missing = sorted(set(order.required_skills) - set(tech.skills))
        recommendations.append({'technician_id': tech.id, 'name': tech.name, 'matched_skills': matched, 'missing_skills': missing, 'match_ratio': round(len(matched) / max(1, len(set(order.required_skills))), 2)})
    return sorted(recommendations, key=lambda x: (-x['match_ratio'], x['name']))


@app.post('/api/work-orders/{work_order_id}/dispatch', response_model=WorkOrderOut)
def dispatch_work_order(work_order_id: int, data: DispatchIn, db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    start, end = aware(data.scheduled_start), aware(data.scheduled_end)
    now = datetime.now(timezone.utc)
    if start < now: raise HTTPException(422, 'Scheduling cannot start in the past')
    # Lock the technician row to serialize dispatch decisions in PostgreSQL.
    tech = db.scalar(select(Technician).where(Technician.id == data.technician_id, Technician.active.is_(True)).with_for_update())
    if tech is None: raise HTTPException(404, 'Active technician not found')
    row = db.get(WorkOrder, work_order_id)
    if row is None: raise HTTPException(404, 'Work order not found')
    if row.status in (WorkStatus.COMPLETED, WorkStatus.CANCELLED, WorkStatus.IN_PROGRESS, WorkStatus.BLOCKED): raise HTTPException(409, 'Work order cannot be dispatched in its current state')
    if row.version != data.expected_version: raise HTTPException(409, 'Work order was changed; refresh before dispatching')
    if row.status in (WorkStatus.COMPLETED, WorkStatus.CANCELLED, WorkStatus.IN_PROGRESS, WorkStatus.BLOCKED): raise HTTPException(409, 'Work order cannot be dispatched in its current state')
    missing = sorted(set(row.required_skills) - set(tech.skills))
    if missing:
        missing_text = ', '.join(missing)
        raise HTTPException(422, f'Technician lacks required skills: {missing_text}')
    overlap = db.scalar(select(WorkOrder.id).where(
        WorkOrder.technician_id == tech.id, WorkOrder.id != row.id,
        WorkOrder.status.in_([WorkStatus.SCHEDULED, WorkStatus.IN_PROGRESS, WorkStatus.BLOCKED]),
        WorkOrder.scheduled_start < end, WorkOrder.scheduled_end > start
    ).limit(1))
    if overlap is not None: raise HTTPException(409, 'Technician already has an overlapping assignment')
    result = db.execute(update(WorkOrder).where(WorkOrder.id == row.id, WorkOrder.version == data.expected_version).values(technician_id=tech.id, scheduled_start=start, scheduled_end=end, status=WorkStatus.SCHEDULED, version=WorkOrder.version + 1, updated_at=utcnow()))
    if result.rowcount != 1: db.rollback(); raise HTTPException(409, 'Concurrent dispatch conflict; refresh and retry')
    audit(db, actor, 'work_order', row.id, 'dispatched', {'technician_id': tech.id, 'version': data.expected_version + 1})
    db.commit(); db.refresh(row); return row


@app.post('/api/work-orders/{work_order_id}/start', response_model=WorkOrderOut)
def start_work_order(work_order_id: int, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    if actor.role not in (Role.ADMIN, Role.DISPATCHER, Role.TECHNICIAN): raise HTTPException(403, 'Role cannot start work')
    if row.status != WorkStatus.SCHEDULED: raise HTTPException(409, 'Only scheduled work orders can be started')
    row.status = WorkStatus.IN_PROGRESS; row.version += 1
    audit(db, actor, 'work_order', row.id, 'started', {'version': row.version}); db.commit(); db.refresh(row); return row


@app.patch('/api/work-orders/{work_order_id}/checklist/{item_id}')
def update_checklist(work_order_id: int, item_id: int, data: ChecklistIn, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    if actor.role not in (Role.ADMIN, Role.DISPATCHER, Role.TECHNICIAN):
        raise HTTPException(403, 'Role cannot update checklists')
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    item = db.scalar(select(ChecklistItem).where(ChecklistItem.id == item_id).with_for_update())
    if item is None or item.work_order_id != row.id: raise HTTPException(404, 'Checklist item not found')
    if row.status != WorkStatus.IN_PROGRESS: raise HTTPException(409, 'Checklist can only be updated while work is in progress')
    item.completed = data.completed; item.completed_by = actor.id if data.completed else None; item.completed_at = utcnow() if data.completed else None
    row.version += 1; audit(db, actor, 'checklist_item', item.id, 'updated', {'completed': data.completed, 'work_order_id': row.id}); db.commit()
    return {'id': item.id, 'completed': item.completed, 'work_order_version': row.version}


@app.post('/api/parts', status_code=201)
def create_part(sku: str, name: str, quantity_on_hand: int = Query(ge=0), db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    row = Part(sku=sku.strip(), name=name.strip(), quantity_on_hand=quantity_on_hand); db.add(row)
    try: db.flush(); audit(db, actor, 'part', row.id, 'created'); db.commit(); db.refresh(row)
    except IntegrityError: db.rollback(); raise HTTPException(409, 'Part SKU already exists')
    return {'id': row.id, 'sku': row.sku, 'name': row.name, 'quantity_on_hand': row.quantity_on_hand}


@app.post('/api/work-orders/{work_order_id}/parts', status_code=201)
def record_part_use(work_order_id: int, data: PartUseIn, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    if actor.role not in (Role.ADMIN, Role.DISPATCHER, Role.TECHNICIAN): raise HTTPException(403, 'Role cannot record parts')
    if row.status != WorkStatus.IN_PROGRESS: raise HTTPException(409, 'Parts can only be recorded while work is in progress')
    part = db.scalar(select(Part).where(Part.id == data.part_id).with_for_update())
    if part is None: raise HTTPException(404, 'Part not found')
    if part.quantity_on_hand < data.quantity: raise HTTPException(409, 'Insufficient part stock')
    part.quantity_on_hand -= data.quantity
    usage = PartUsage(work_order_id=row.id, part_id=part.id, quantity=data.quantity, recorded_by=actor.id)
    db.add(usage); row.version += 1
    audit(db, actor, 'work_order', row.id, 'part_used', {'part_id': part.id, 'quantity': data.quantity}); db.commit()
    return {'part_id': part.id, 'quantity_used': data.quantity, 'remaining': part.quantity_on_hand}


@app.post('/api/work-orders/{work_order_id}/block', response_model=WorkOrderOut)
def block_work_order(work_order_id: int, reason: str, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    if actor.role not in (Role.ADMIN, Role.DISPATCHER, Role.TECHNICIAN):
        raise HTTPException(403, 'Role cannot block work orders')
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    if row.status != WorkStatus.IN_PROGRESS: raise HTTPException(409, 'Only in-progress work can be blocked')
    row.status = WorkStatus.BLOCKED; row.description = (row.description + f'\nBlock reason: {reason[:500]}').strip(); row.version += 1
    audit(db, actor, 'work_order', row.id, 'blocked', {'reason': reason[:500]}); db.commit(); db.refresh(row); return row


@app.post('/api/work-orders/{work_order_id}/resume', response_model=WorkOrderOut)
def resume_work_order(work_order_id: int, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    if actor.role not in (Role.ADMIN, Role.DISPATCHER, Role.TECHNICIAN):
        raise HTTPException(403, 'Role cannot resume work')
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    if row.status != WorkStatus.BLOCKED:
        raise HTTPException(409, 'Only blocked work orders can be resumed')
    row.status = WorkStatus.IN_PROGRESS
    row.version += 1
    audit(db, actor, 'work_order', row.id, 'resumed', {'version': row.version})
    db.commit(); db.refresh(row); return row


@app.post('/api/work-orders/{work_order_id}/complete', response_model=WorkOrderOut)
def complete_work_order(work_order_id: int, data: CompleteIn, db: Session = Depends(get_db), actor: User = Depends(current_user)):
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    require_assigned_technician(row, actor)
    if actor.role not in (Role.ADMIN, Role.DISPATCHER, Role.TECHNICIAN): raise HTTPException(403, 'Role cannot complete work')
    if row.status != WorkStatus.IN_PROGRESS: raise HTTPException(409, 'Only in-progress work can be completed')
    if row.version != data.expected_version: raise HTTPException(409, 'Work order changed; refresh before signing off')
    checklist = db.scalars(select(ChecklistItem).where(ChecklistItem.work_order_id == row.id)).all()
    incomplete = [x.label for x in checklist if x.required and not x.completed]
    if incomplete: raise HTTPException(409, 'Required checklist items remain incomplete')
    row.status = WorkStatus.COMPLETED; row.customer_signoff_name = data.customer_signoff_name.strip(); row.customer_signed_at = utcnow(); row.completion_notes = data.completion_notes; row.version += 1
    audit(db, actor, 'work_order', row.id, 'completed', {'customer_signoff_recorded': True, 'version': row.version}); db.commit(); db.refresh(row); return row



@app.post('/api/work-orders/{work_order_id}/cancel', response_model=WorkOrderOut)
def cancel_work_order(work_order_id: int, reason: str, db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    row = db.scalar(select(WorkOrder).where(WorkOrder.id == work_order_id).with_for_update())
    if row is None: raise HTTPException(404, 'Work order not found')
    if row.status in (WorkStatus.COMPLETED, WorkStatus.CANCELLED, WorkStatus.IN_PROGRESS):
        raise HTTPException(409, 'Work order cannot be cancelled in its current state')
    row.status = WorkStatus.CANCELLED
    row.technician_id = None
    row.scheduled_start = None
    row.scheduled_end = None
    row.version += 1
    audit(db, actor, 'work_order', row.id, 'cancelled', {'reason': reason[:500], 'version': row.version})
    db.commit(); db.refresh(row); return row


@app.get('/api/reports/sla')
def sla_report(db: Session = Depends(get_db), actor: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER, Role.VIEWER))):
    now = utcnow()
    rows = db.scalars(select(WorkOrder).where(WorkOrder.status.not_in([WorkStatus.COMPLETED, WorkStatus.CANCELLED]), WorkOrder.sla_due_at.is_not(None)).order_by(WorkOrder.sla_due_at)).all()
    report = []
    for row in rows:
        due = aware(row.sla_due_at)
        report.append({'work_order_id': row.id, 'reference': row.reference, 'priority': row.priority.value, 'status': row.status.value, 'sla_due_at': due, 'sla_state': 'OVERDUE' if due < now else 'ON_TRACK'})
    return {'open_with_sla': len(report), 'overdue': sum(x['sla_state'] == 'OVERDUE' for x in report), 'items': report}


@app.get('/api/audit-events')
def list_audit_events(limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db), _: User = Depends(require_roles(Role.ADMIN, Role.DISPATCHER))):
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)).all()
    return [{'id': e.id, 'actor_user_id': e.actor_user_id, 'entity_type': e.entity_type, 'entity_id': e.entity_id, 'action': e.action, 'details': e.details, 'created_at': e.created_at} for e in events]

# Keep static assets on the same origin as the bearer-token API.
_WEB_DIR = Path(__file__).resolve().parent.parent / 'web'
if _WEB_DIR.is_dir():
    app.mount('/', StaticFiles(directory=str(_WEB_DIR), html=True), name='web')
