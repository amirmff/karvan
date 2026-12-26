import re
import unicodedata
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

SLUG_MAX_LENGTH = 120
SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
CURRENCY_PATTERN = r"^[A-Z]{3}$"

_NON_NULLABLE_UPDATE_FIELDS = frozenset(
    {"sku", "name", "description", "category", "price_cents", "currency", "stock", "tags"}
)


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    return slug[:SLUG_MAX_LENGTH].rstrip("-")


def _blank_slug_to_none(value: object) -> object:
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    return value


class _Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Product(BaseModel):
    id: str
    sku: str
    name: str
    slug: str
    description: str
    category: str
    price_cents: int
    currency: str
    stock: int
    tags: list[str]
    image_url: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _normalize_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class ProductCreate(_Input):
    sku: str = Field(min_length=3, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=SLUG_MAX_LENGTH, pattern=SLUG_PATTERN)
    description: str = Field(default="", max_length=2000)
    category: str = Field(min_length=1, max_length=60)
    price_cents: int = Field(ge=0)
    currency: str = Field(default="USD", pattern=CURRENCY_PATTERN)
    stock: int = Field(ge=0)
    tags: list[str] = Field(default_factory=list)
    image_url: HttpUrl | None = None

    @field_validator("slug", mode="before")
    @classmethod
    def _blank_slug_means_auto(cls, value: object) -> object:
        return _blank_slug_to_none(value)


class ProductUpdate(_Input):
    sku: str | None = Field(default=None, min_length=3, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=SLUG_MAX_LENGTH, pattern=SLUG_PATTERN)
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, min_length=1, max_length=60)
    price_cents: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=CURRENCY_PATTERN)
    stock: int | None = Field(default=None, ge=0)
    tags: list[str] | None = None
    image_url: HttpUrl | None = None

    @field_validator("slug", mode="before")
    @classmethod
    def _blank_slug_means_regenerate(cls, value: object) -> object:
        return _blank_slug_to_none(value)

    @model_validator(mode="after")
    def _require_usable_patch(self) -> "ProductUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for name in sorted(self.model_fields_set & _NON_NULLABLE_UPDATE_FIELDS):
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class ProductListResponse(BaseModel):
    items: list[Product]
    page: int
    limit: int
    total: int
    pages: int


class CategorySummary(BaseModel):
    name: str
    product_count: int
