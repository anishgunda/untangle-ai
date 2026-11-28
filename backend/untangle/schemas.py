from datetime import date
from decimal import Decimal
from typing import Generic, Literal, TypeVar
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

Currency = Literal["GBP", "USD", "EUR"]
Cycle = Literal["weekly", "monthly", "quarterly", "yearly"]
Category = Literal["Entertainment", "Productivity", "Lifestyle", "Storage", "Other"]
Reminder = Literal["", "1", "3", "7", "14"]
Icon = Literal["play", "music", "layers", "cloud", "pen", "fitness", "book", "box"]
Color = Literal["violet", "indigo", "mint", "sky", "rose", "amber", "slate"]
Appearance = Literal["light", "dark", "system"]
SubscriptionStatus = Literal["active", "cancelled"]
Scenario = Literal["standard", "login", "confusing", "error"]
TaskStatus = Literal["created", "starting", "running", "waiting_for_login", "waiting_for_approval", "paused", "verifying", "completed", "failed", "cancelled"]
Stage = Literal["account", "login", "membership", "help", "offer", "receipt", "error"]
ActivityType = Literal["added", "edited", "deleted", "attempt", "approved", "rejected", "completed", "failed", "exited"]

T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    data: T


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    limit: int
    total: int


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SubscriptionInput(Input):
    provider: str = Field(min_length=1, max_length=80)
    plan: str = Field(min_length=1, max_length=80)
    website: str = Field(max_length=300)
    category: Category
    amount: Decimal = Field(ge=Decimal(".01"), le=Decimal("1000000"), decimal_places=2, allow_inf_nan=False)
    currency: Currency
    cycle: Cycle
    nextBilling: str
    reminder: Reminder
    notes: str = Field(max_length=1500)
    autoRenew: StrictBool
    icon: Icon
    color: Color

    @field_validator("amount", mode="before")
    @classmethod
    def numeric_amount(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            raise ValueError("Enter a numeric price.")
        return value

    @field_validator("website")
    @classmethod
    def safe_website(cls, value: str) -> str:
        if not value:
            return value
        parts = urlsplit(value)
        if (not value.lower().startswith(("https://", "http://")) or not parts.hostname or parts.username is not None
                or parts.password is not None or "?" in value or "#" in value or "\\" in value
                or any(ord(char) < 33 for char in value)):
            raise ValueError("Enter an HTTP or HTTPS website URL without credentials, query parameters or fragments.")
        return value

    @field_validator("nextBilling")
    @classmethod
    def billing_date(cls, value: str) -> str:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value or parsed.year < 1900:
            raise ValueError("Enter a billing date in YYYY-MM-DD format from 1900 to 9999.")
        return value


class Patch(Input):
    @model_validator(mode="after")
    def check_changes(self):
        changes = self.model_dump(exclude_unset=True)
        if not changes or any(value is None for value in changes.values()):
            raise ValueError("Provide one or more fields with non-null values.")
        return self


class SubscriptionPatch(Patch):
    provider: str | None = Field(default=None, min_length=1, max_length=80)
    plan: str | None = Field(default=None, min_length=1, max_length=80)
    website: str | None = Field(default=None, max_length=300)
    category: Category | None = None
    amount: int | float | None = None
    currency: Currency | None = None
    cycle: Cycle | None = None
    nextBilling: str | None = None
    reminder: Reminder | None = None
    notes: str | None = Field(default=None, max_length=1500)
    autoRenew: StrictBool | None = None
    icon: Icon | None = None
    color: Color | None = None

    @field_validator("amount", mode="before")
    @classmethod
    def numeric_amount(cls, value):
        return SubscriptionInput.numeric_amount(value)


class Preferences(Patch):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    currency: Currency | None = None
    appearance: Appearance | None = None
    reminder: Reminder | None = None
    renewalAlerts: StrictBool | None = None
    savingsAlerts: StrictBool | None = None


class SubscriptionOut(BaseModel):
    id: UUID
    provider: str
    plan: str
    website: str
    category: Category
    amount: float
    currency: Currency
    cycle: Cycle
    nextBilling: date
    reminder: Reminder
    notes: str
    autoRenew: bool
    icon: Icon
    color: Color
    status: SubscriptionStatus
    createdAt: str
    updatedAt: str
    cancelledAt: str | None = None


class SettingsOut(BaseModel):
    name: str
    email: str
    currency: Currency
    appearance: Appearance
    reminder: Reminder
    renewalAlerts: bool
    savingsAlerts: bool


class ProfileOut(BaseModel):
    mode: Literal["account", "demo"]
    workspaceId: UUID
    displayName: str
    email: str | None


class MoneyForecast(BaseModel):
    currency: Currency
    annual: float


class ActivityOut(BaseModel):
    id: UUID
    subscriptionId: UUID | None
    provider: str
    type: ActivityType
    at: str
    detail: str
    savings: MoneyForecast | None = None


class EventOut(BaseModel):
    at: str
    message: str
    status: TaskStatus


class ApprovalOut(BaseModel):
    id: UUID
    title: str
    message: str


class TaskOut(BaseModel):
    id: UUID
    subscriptionId: UUID | None
    scenario: Scenario
    status: TaskStatus
    stage: Stage
    pausedFrom: TaskStatus | None = None
    approval: ApprovalOut | None = None
    events: list[EventOut]


class TaskInput(Input):
    subscriptionId: UUID
    scenario: Scenario = "standard"


class ApprovalInput(Input):
    approvalId: UUID


class CurrencyTotals(BaseModel):
    currency: Currency
    activeCount: int
    yearly: float
    monthly: float
    potential: float


class SummaryOut(BaseModel):
    defaultCurrency: Currency
    totals: list[CurrencyTotals]


class TrendPoint(BaseModel):
    month: str
    spend: float


class CategoryTotal(BaseModel):
    name: Category
    color: str
    amount: float


class SpendingOut(BaseModel):
    currency: Currency
    categories: list[CategoryTotal]
    history: list[TrendPoint]


class RenewalOut(BaseModel):
    item: SubscriptionOut
    date: date


class OpportunityOut(BaseModel):
    item: SubscriptionOut
    annual: float


class SavingsOut(BaseModel):
    currency: Currency
    potential: float
    opportunities: list[OpportunityOut]
    actualConfirmed: int
    simulatedAvoidedAnnualForecast: float
    verifiedAvoidedAnnualForecast: float


class WorkspaceOut(BaseModel):
    mode: Literal["account", "demo"]
    subscriptions: list[SubscriptionOut]
    settings: SettingsOut
    tasks: list[TaskOut]
    activities: list[ActivityOut]
    subscriptionActivity: list[ActivityOut]
    summary: CurrencyTotals
    history: list[TrendPoint]
    simulatedAvoidedAnnualForecast: float
    verifiedAvoidedAnnualForecast: float


class Pagination(Input):
    page: int = Field(default=1, ge=1, le=10000)
    limit: int = Field(default=25, ge=1, le=100)


class SubscriptionQuery(Pagination):
    q: str | None = Field(default=None, max_length=100)
    status: SubscriptionStatus | None = None
    category: Category | None = None
    currency: Currency | None = None
    sort: Literal["name", "renewal", "cost"] = "renewal"


class ActivityQuery(Pagination):
    type: ActivityType | None = None
