from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from .models import Priority, Role, WorkStatus


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: int
    email: str
    role: Role
    model_config = ConfigDict(from_attributes=True)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = 'bearer'
    user: UserOut


class CustomerIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    email: str = Field(default='', max_length=254)
    phone: str = Field(default='', max_length=40)
    address: str = Field(default='', max_length=300)


class TechnicianIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    email: EmailStr
    skills: list[str] = Field(default_factory=list, max_length=30)

    @field_validator('skills')
    @classmethod
    def normalize_skills(cls, value):
        cleaned = sorted({s.strip().lower() for s in value if s.strip()})
        if any(len(s) > 60 for s in cleaned):
            raise ValueError('Skill names must be 60 characters or fewer.')
        return cleaned


class AssetIn(BaseModel):
    customer_id: int
    label: str = Field(min_length=2, max_length=160)
    serial_number: str = Field(min_length=2, max_length=100)
    asset_type: str = Field(min_length=2, max_length=100)
    location: str = Field(default='', max_length=300)


class WorkOrderIn(BaseModel):
    customer_id: int
    asset_id: int | None = None
    title: str = Field(min_length=4, max_length=180)
    description: str = Field(default='', max_length=5000)
    required_skills: list[str] = Field(default_factory=list, max_length=20)
    priority: Priority = Priority.NORMAL
    sla_due_at: datetime | None = None
    checklist: list[str] = Field(default_factory=list, max_length=30)

    @field_validator('required_skills')
    @classmethod
    def normalize_required_skills(cls, value):
        cleaned = sorted({s.strip().lower() for s in value if s.strip()})
        if any(len(s) > 60 for s in cleaned):
            raise ValueError('Skill names must be 60 characters or fewer.')
        return cleaned


class DispatchIn(BaseModel):
    technician_id: int
    scheduled_start: datetime
    scheduled_end: datetime
    expected_version: int = Field(ge=1)

    @field_validator('scheduled_start', 'scheduled_end')
    @classmethod
    def require_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Schedule datetimes must include a timezone offset.')
        return value

    @field_validator('scheduled_end')
    @classmethod
    def end_after_start(cls, value, info):
        start = info.data.get('scheduled_start')
        if start and value <= start:
            raise ValueError('scheduled_end must be after scheduled_start')
        return value


class ChecklistIn(BaseModel):
    completed: bool


class PartUseIn(BaseModel):
    part_id: int
    quantity: int = Field(gt=0, le=10000)


class CompleteIn(BaseModel):
    customer_signoff_name: str = Field(min_length=2, max_length=160)
    completion_notes: str = Field(default='', max_length=3000)
    expected_version: int = Field(ge=1)


class WorkOrderOut(BaseModel):
    id: int
    reference: str
    customer_id: int
    asset_id: int | None
    title: str
    description: str
    required_skills: list[str]
    priority: Priority
    status: WorkStatus
    sla_due_at: datetime | None
    technician_id: int | None
    scheduled_start: datetime | None
    scheduled_end: datetime | None
    version: int
    customer_signoff_name: str
    customer_signed_at: datetime | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)
