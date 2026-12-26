from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Customer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=64)
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(default="", max_length=255)


class OrderItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    product_id: str = ""
    name: str = ""
    quantity: int = Field(ge=1)
    unit_price_cents: int
    line_total_cents: int


class ShippingAddress(BaseModel):
    model_config = ConfigDict(extra="ignore")

    full_name: str = ""
    address_line: str = ""
    city: str = ""
    postal_code: str = ""
    country: str = ""


class OrderData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: str = Field(min_length=1, max_length=64)
    customer: Customer
    items: list[OrderItem] = Field(default_factory=list)
    subtotal_cents: int = 0
    shipping_cents: int = 0
    total_cents: int = 0
    currency: str = "USD"
    shipping: ShippingAddress | None = None
    failure_code: str | None = None
    failure_message: str | None = None


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(min_length=1, max_length=128)
    event_type: Literal["order.paid", "order.payment_failed"]
    occurred_at: datetime | None = None
    data: OrderData


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    event_type: str
    order_id: str
    user_id: str
    recipient_email: str
    recipient_name: str
    subject: str
    body_text: str
    status: str
    error: str | None = None
    provider_message_id: str | None = None
    created_at: datetime
    updated_at: datetime
    sent_at: datetime | None = None

    @field_validator("created_at", "updated_at", "sent_at", mode="after")
    @classmethod
    def _assume_utc(cls, value: datetime | None) -> datetime | None:
        # SQLite drops timezone information; stored timestamps are always UTC.
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    page: int
    limit: int
    total: int
    pages: int
