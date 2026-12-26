from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PaymentToken = Literal[
    "tok_success",
    "tok_declined",
    "tok_insufficient_funds",
    "tok_timeout",
    "tok_error",
]
OrderStatus = Literal[
    "PAYMENT_PENDING",
    "PAYMENT_FAILED",
    "PAID",
    "SHIPPED",
    "DELIVERED",
    "CANCELLED",
]


class ShippingAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=120)
    address_line: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=80)
    postal_code: str = Field(min_length=1, max_length=20)
    country: str = Field(min_length=1, max_length=80)

    @field_validator("full_name", "address_line", "city", "postal_code", "country")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("This field cannot be blank")
        return cleaned


class OrderItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(min_length=3, max_length=64)
    quantity: int = Field(ge=1, le=20)


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[OrderItemCreate] = Field(min_length=1, max_length=20)
    shipping: ShippingAddress
    payment_token: PaymentToken = "tok_success"

    @model_validator(mode="after")
    def no_duplicate_products(self) -> "OrderCreate":
        ids = [item.product_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each product may appear only once in an order")
        return self


class OrderItemOut(BaseModel):
    product_id: str
    sku: str
    name: str
    unit_price_cents: int
    quantity: int
    line_total_cents: int


class OrderEventOut(BaseModel):
    event_type: str
    note: str | None = None
    created_at: datetime


class PaymentInfo(BaseModel):
    payment_id: str | None = None
    status: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None


class OrderOut(BaseModel):
    id: str
    user_id: str
    customer_email: str
    status: str
    subtotal_cents: int
    shipping_cents: int
    total_cents: int
    currency: str
    items: list[OrderItemOut]
    shipping: ShippingAddress
    payment: PaymentInfo
    events: list[OrderEventOut]
    created_at: datetime
    updated_at: datetime


class OrderListResponse(BaseModel):
    items: list[OrderOut]
    page: int
    limit: int
    total: int
    pages: int


class OrderStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["SHIPPED", "DELIVERED", "CANCELLED"]
    note: str | None = Field(default=None, max_length=300)

    @field_validator("note")
    @classmethod
    def clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None
