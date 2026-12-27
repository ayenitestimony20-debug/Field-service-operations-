from datetime import datetime, timezone
from enum import Enum
from sqlalchemy import Boolean, CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Integer, String, Text, JSON, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Role(str, Enum):
    ADMIN = 'ADMIN'
    DISPATCHER = 'DISPATCHER'
    TECHNICIAN = 'TECHNICIAN'
    VIEWER = 'VIEWER'


class WorkStatus(str, Enum):
    REQUESTED = 'REQUESTED'
    SCHEDULED = 'SCHEDULED'
    IN_PROGRESS = 'IN_PROGRESS'
    BLOCKED = 'BLOCKED'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class Priority(str, Enum):
    LOW = 'LOW'
    NORMAL = 'NORMAL'
    HIGH = 'HIGH'
    URGENT = 'URGENT'


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(SAEnum(Role), default=Role.VIEWER)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey('technicians.id'), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Customer(Base):
    __tablename__ = 'customers'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(254), default='')
    phone: Mapped[str] = mapped_column(String(40), default='')
    address: Mapped[str] = mapped_column(String(300), default='')
    assets: Mapped[list['Asset']] = relationship(back_populates='customer')


class Asset(Base):
    __tablename__ = 'assets'
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id', ondelete='RESTRICT'), index=True)
    label: Mapped[str] = mapped_column(String(160))
    serial_number: Mapped[str] = mapped_column(String(100), unique=True)
    asset_type: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(300), default='')
    customer: Mapped[Customer] = relationship(back_populates='assets')


class Technician(Base):
    __tablename__ = 'technicians'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    users: Mapped[list[User]] = relationship()


class WorkOrder(Base):
    __tablename__ = 'work_orders'
    __table_args__ = (Index('ix_work_orders_schedule', 'technician_id', 'scheduled_start', 'scheduled_end'), CheckConstraint('(scheduled_start IS NULL AND scheduled_end IS NULL) OR (scheduled_start < scheduled_end)', name='ck_work_order_schedule_range'))
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey('customers.id', ondelete='RESTRICT'))
    asset_id: Mapped[int | None] = mapped_column(ForeignKey('assets.id', ondelete='RESTRICT'), nullable=True)
    title: Mapped[str] = mapped_column(String(180))
    description: Mapped[str] = mapped_column(Text, default='')
    required_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    priority: Mapped[Priority] = mapped_column(SAEnum(Priority), default=Priority.NORMAL)
    status: Mapped[WorkStatus] = mapped_column(SAEnum(WorkStatus), default=WorkStatus.REQUESTED)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey('technicians.id'), nullable=True)
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    completion_notes: Mapped[str] = mapped_column(Text, default='')
    customer_signoff_name: Mapped[str] = mapped_column(String(160), default='')
    customer_signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    checklist: Mapped[list['ChecklistItem']] = relationship(back_populates='work_order', cascade='all, delete-orphan')
    parts: Mapped[list['PartUsage']] = relationship(back_populates='work_order', cascade='all, delete-orphan')


class ChecklistItem(Base):
    __tablename__ = 'checklist_items'
    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey('work_orders.id', ondelete='CASCADE'), index=True)
    label: Mapped[str] = mapped_column(String(180))
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    work_order: Mapped[WorkOrder] = relationship(back_populates='checklist')


class Part(Base):
    __tablename__ = 'parts'
    __table_args__ = (CheckConstraint('quantity_on_hand >= 0', name='ck_part_stock_nonnegative'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    quantity_on_hand: Mapped[int] = mapped_column(Integer, default=0)


class PartUsage(Base):
    __tablename__ = 'part_usage'
    __table_args__ = (CheckConstraint('quantity > 0', name='ck_part_usage_positive'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey('work_orders.id', ondelete='CASCADE'))
    part_id: Mapped[int] = mapped_column(ForeignKey('parts.id', ondelete='RESTRICT'))
    quantity: Mapped[int] = mapped_column(Integer)
    recorded_by: Mapped[int] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    work_order: Mapped[WorkOrder] = relationship(back_populates='parts')
    part: Mapped[Part] = relationship()


class AuditEvent(Base):
    __tablename__ = 'audit_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), nullable=True)
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[str] = mapped_column(String(80), index=True)
    action: Mapped[str] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
