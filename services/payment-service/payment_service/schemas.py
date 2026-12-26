from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PaymentStatus = Literal["succeeded", "failed"]
PaymentToken = Literal[
    "tok_success",
    "tok_declined",
    "tok_insufficient_funds",
    "tok_timeout",
    "tok_error",
]


class PaymentCreate(BaseModel):
    order_id: str = Field(min_length=3, max_length=64)
    amount_cents: int = Field(ge=1, strict=True)
    currency: Literal["USD"] = "USD"
    payment_token: PaymentToken


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    idempotency_key: str
    order_id: str
    user_id: str
    amount_cents: int
    currency: str
    status: PaymentStatus
    failure_code: str | None
    failure_message: str | None
    provider_reference: str | None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="after")
    @classmethod
    def as_utc(cls, value: datetime) -> datetime:
        # SQLite returns naive datetimes even for timezone-aware columns.
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class PaymentListOut(BaseModel):
    items: list[PaymentOut]
    page: int
    limit: int
    total: int
    pages: int
