import copy
import re
from datetime import datetime
from typing import Any, Sequence

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import BulkWriteError, DuplicateKeyError, PyMongoError

from karvan_common.ids import new_id
from karvan_common.timeutil import utcnow

from .models import SLUG_MAX_LENGTH, CategorySummary, Product
from .seed import SEED_PRODUCTS

SORT_ORDERS: dict[str, list[tuple[str, int]]] = {
    "newest": [("created_at", DESCENDING), ("_id", ASCENDING)],
    "price_asc": [("price_cents", ASCENDING), ("_id", ASCENDING)],
    "price_desc": [("price_cents", DESCENDING), ("_id", ASCENDING)],
    "name": [("name_lower", ASCENDING), ("_id", ASCENDING)],
}


class DuplicateProductError(Exception):
    def __init__(self, field: str | None = None):
        self.field = field
        messages = {
            "sku": "A product with this SKU already exists",
            "slug": "A product with this slug already exists",
        }
        super().__init__(messages.get(field, "A product with this SKU or slug already exists"))


def _now_ms() -> datetime:
    # MongoDB keeps dates to the millisecond; trimming here makes a write response
    # identical to what a later read returns.
    now = utcnow()
    return now.replace(microsecond=(now.microsecond // 1000) * 1000)


def _to_product(document: dict[str, Any]) -> Product:
    return Product(
        id=document["_id"],
        sku=document["sku"],
        name=document["name"],
        slug=document["slug"],
        description=document["description"],
        category=document["category"],
        price_cents=document["price_cents"],
        currency=document["currency"],
        stock=document["stock"],
        tags=document["tags"],
        image_url=document.get("image_url"),
        created_at=document["created_at"],
        updated_at=document["updated_at"],
    )


def _build_filter(
    *,
    q: str | None,
    category: str | None,
    min_price: int | None,
    max_price: int | None,
    in_stock: bool | None,
) -> dict[str, Any]:
    conditions: list[dict[str, Any]] = []
    if q and q.strip():
        # Escape user input so regex metacharacters are matched as literal text.
        pattern = re.escape(q.strip())
        rx = {"$regex": pattern, "$options": "i"}
        conditions.append(
            {"$or": [{"name": rx}, {"description": rx}, {"tags": rx}, {"category": rx}]}
        )
    if category and category.strip():
        conditions.append({"category_lower": category.strip().lower()})
    if min_price is not None or max_price is not None:
        price_range: dict[str, int] = {}
        if min_price is not None:
            price_range["$gte"] = min_price
        if max_price is not None:
            price_range["$lte"] = max_price
        conditions.append({"price_cents": price_range})
    if in_stock is not None:
        conditions.append({"stock": {"$gt": 0} if in_stock else {"$lte": 0}})
    if not conditions:
        return {}
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


class ProductRepository:
    def __init__(self, db: Database):
        self._db = db
        self._products: Collection = db["products"]

    def ping(self) -> bool:
        try:
            self._db.command("ping")
        except PyMongoError:
            return False
        return True

    def ensure_indexes(self) -> None:
        self._products.create_index([("sku", ASCENDING)], unique=True, name="uniq_sku")
        self._products.create_index([("slug", ASCENDING)], unique=True, name="uniq_slug")
        # Case-insensitive exact category matches and name sorting run on the
        # lower-cased fields so MongoDB and mongomock behave the same.
        self._products.create_index([("category", ASCENDING)])
        self._products.create_index([("category_lower", ASCENDING)])
        self._products.create_index([("price_cents", ASCENDING)])
        self._products.create_index([("created_at", DESCENDING)])
        self._products.create_index([("name_lower", ASCENDING)])
        # Search is substring based, which a MongoDB text index cannot serve.

    def count(self) -> int:
        return self._products.count_documents({})

    def seed_if_empty(self, documents: Sequence[dict[str, Any]] | None = None) -> int:
        if self._products.count_documents({}) > 0:
            return 0
        source = SEED_PRODUCTS if documents is None else documents
        batch = [copy.deepcopy(document) for document in source]
        if not batch:
            return 0
        try:
            result = self._products.insert_many(batch, ordered=False)
        except DuplicateKeyError:
            return 0
        except BulkWriteError as exc:
            errors = exc.details.get("writeErrors", [])
            if errors and all(error.get("code") == 11000 for error in errors):
                # Another instance seeded the same deterministic ids first.
                return 0
            raise
        return len(result.inserted_ids)

    def _field_taken(self, field: str, value: str, exclude_id: str | None = None) -> bool:
        query: dict[str, Any] = {field: value}
        if exclude_id is not None:
            query["_id"] = {"$ne": exclude_id}
        return self._products.find_one(query, {"_id": 1}) is not None

    def _check_unique(
        self,
        *,
        sku: str | None = None,
        slug: str | None = None,
        exclude_id: str | None = None,
    ) -> None:
        if sku is not None and self._field_taken("sku", sku, exclude_id):
            raise DuplicateProductError("sku")
        if slug is not None and self._field_taken("slug", slug, exclude_id):
            raise DuplicateProductError("slug")

    def unique_slug(self, base: str, *, exclude_id: str | None = None) -> str:
        base = base[:SLUG_MAX_LENGTH].rstrip("-") or "product"
        candidate = base
        suffix = 2
        while self._field_taken("slug", candidate, exclude_id):
            tail = f"-{suffix}"
            candidate = f"{base[: SLUG_MAX_LENGTH - len(tail)].rstrip('-')}{tail}"
            suffix += 1
        return candidate

    def list_products(
        self,
        *,
        q: str | None,
        category: str | None,
        min_price: int | None,
        max_price: int | None,
        in_stock: bool | None,
        sort: str,
        page: int,
        limit: int,
    ) -> tuple[list[Product], int]:
        query = _build_filter(
            q=q,
            category=category,
            min_price=min_price,
            max_price=max_price,
            in_stock=in_stock,
        )
        total = self._products.count_documents(query)
        documents = (
            self._products.find(query)
            .sort(SORT_ORDERS[sort])
            .skip((page - 1) * limit)
            .limit(limit)
        )
        return [_to_product(document) for document in documents], total

    def get_product(self, id_or_slug: str) -> Product | None:
        document = self._products.find_one(
            {"$or": [{"_id": id_or_slug}, {"slug": id_or_slug}]}
        )
        return _to_product(document) if document is not None else None

    def get_product_document(self, product_id: str) -> dict[str, Any] | None:
        return self._products.find_one({"_id": product_id})

    def create_product(self, data: dict[str, Any], *, slug: str) -> Product:
        name = data["name"]
        category = data["category"]
        self._check_unique(sku=data["sku"], slug=slug)
        now = _now_ms()
        document: dict[str, Any] = {
            "_id": new_id("prd"),
            "sku": data["sku"],
            "name": name,
            "name_lower": name.lower(),
            "slug": slug,
            "description": data["description"],
            "category": category,
            "category_lower": category.lower(),
            "price_cents": data["price_cents"],
            "currency": data["currency"],
            "stock": data["stock"],
            "tags": list(data["tags"]),
            "image_url": data.get("image_url"),
            "created_at": now,
            "updated_at": now,
        }
        try:
            self._products.insert_one(document)
        except DuplicateKeyError as exc:
            raise DuplicateProductError() from exc
        return _to_product(document)

    def update_product(self, product_id: str, changes: dict[str, Any]) -> Product | None:
        self._check_unique(
            sku=changes.get("sku"),
            slug=changes.get("slug"),
            exclude_id=product_id,
        )
        updates = {**changes, "updated_at": _now_ms()}
        try:
            document = self._products.find_one_and_update(
                {"_id": product_id},
                {"$set": updates},
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError as exc:
            raise DuplicateProductError() from exc
        return _to_product(document) if document is not None else None

    def delete_product(self, product_id: str) -> bool:
        result = self._products.delete_one({"_id": product_id})
        return result.deleted_count == 1

    def category_counts(self) -> list[CategorySummary]:
        rows = self._products.aggregate(
            [{"$group": {"_id": "$category", "product_count": {"$sum": 1}}}]
        )
        buckets: dict[str, dict[str, Any]] = {}
        for row in rows:
            name = str(row["_id"])
            count = int(row["product_count"])
            bucket = buckets.setdefault(name.lower(), {"names": {}, "total": 0})
            bucket["names"][name] = bucket["names"].get(name, 0) + count
            bucket["total"] += count
        summaries = [
            CategorySummary(
                name=min(bucket["names"], key=lambda n: (-bucket["names"][n], n)),
                product_count=bucket["total"],
            )
            for bucket in buckets.values()
        ]
        summaries.sort(key=lambda summary: (summary.name.lower(), summary.name))
        return summaries
