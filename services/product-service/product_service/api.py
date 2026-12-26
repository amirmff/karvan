import logging
from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from karvan_common.auth import Principal

from .metrics import CATALOG_SIZE
from .models import (
    CategorySummary,
    Product,
    ProductCreate,
    ProductListResponse,
    ProductUpdate,
    slugify,
)
from .repository import DuplicateProductError, ProductRepository
from .runtime import get_repository

log = logging.getLogger("product_service")

SortOption = Literal["newest", "price_asc", "price_desc", "name"]


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")


def _conflict(exc: DuplicateProductError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _generated_slug(
    repository: ProductRepository,
    name: str,
    *,
    exclude_id: str | None = None,
) -> str:
    return repository.unique_slug(slugify(name) or "product", exclude_id=exclude_id)


def create_router(require_admin: Callable[..., Principal]) -> APIRouter:
    router = APIRouter(tags=["catalog"])

    @router.get("/products", response_model=ProductListResponse)
    def list_products(
        q: str | None = Query(
            default=None,
            description="Case-insensitive substring match on name, description, tags or category",
        ),
        category: str | None = Query(
            default=None,
            description="Exact category name, case-insensitive",
        ),
        min_price: int | None = Query(
            default=None,
            ge=0,
            description="Lowest price in cents, inclusive",
        ),
        max_price: int | None = Query(
            default=None,
            ge=0,
            description="Highest price in cents, inclusive",
        ),
        in_stock: bool | None = Query(
            default=None,
            description="true for stock above zero, false for out-of-stock products",
        ),
        sort: SortOption = Query(default="newest"),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        repository: ProductRepository = Depends(get_repository),
    ) -> ProductListResponse:
        items, total = repository.list_products(
            q=q,
            category=category,
            min_price=min_price,
            max_price=max_price,
            in_stock=in_stock,
            sort=sort,
            page=page,
            limit=limit,
        )
        # An empty catalog has zero pages; a page beyond the end keeps the real total and pages.
        pages = (total + limit - 1) // limit if total else 0
        return ProductListResponse(items=items, page=page, limit=limit, total=total, pages=pages)

    @router.get("/products/{id_or_slug}", response_model=Product)
    def get_product(
        id_or_slug: str,
        repository: ProductRepository = Depends(get_repository),
    ) -> Product:
        product = repository.get_product(id_or_slug)
        if product is None:
            raise _not_found()
        return product

    @router.get("/categories", response_model=list[CategorySummary])
    def list_categories(
        repository: ProductRepository = Depends(get_repository),
    ) -> list[CategorySummary]:
        return repository.category_counts()

    @router.post("/products", response_model=Product, status_code=status.HTTP_201_CREATED)
    def create_product(
        payload: ProductCreate,
        admin: Principal = Depends(require_admin),
        repository: ProductRepository = Depends(get_repository),
    ) -> Product:
        try:
            slug = payload.slug or _generated_slug(repository, payload.name)
            data = payload.model_dump(exclude={"slug"})
            data["image_url"] = str(payload.image_url) if payload.image_url is not None else None
            product = repository.create_product(data, slug=slug)
        except DuplicateProductError as exc:
            raise _conflict(exc) from exc
        CATALOG_SIZE.set(repository.count())
        log.info("Created product id=%s sku=%s admin=%s", product.id, product.sku, admin.id)
        return product

    @router.patch("/products/{product_id}", response_model=Product)
    def update_product(
        product_id: str,
        payload: ProductUpdate,
        admin: Principal = Depends(require_admin),
        repository: ProductRepository = Depends(get_repository),
    ) -> Product:
        existing = repository.get_product_document(product_id)
        if existing is None:
            raise _not_found()
        changes = payload.model_dump(exclude_unset=True)
        try:
            if "slug" in changes:
                requested_slug = changes.pop("slug")
                if requested_slug is None:
                    changes["slug"] = _generated_slug(
                        repository,
                        changes.get("name", existing["name"]),
                        exclude_id=product_id,
                    )
                else:
                    changes["slug"] = requested_slug
            if "image_url" in changes:
                image_url = changes["image_url"]
                changes["image_url"] = str(image_url) if image_url is not None else None
            if "name" in changes:
                changes["name_lower"] = changes["name"].lower()
            if "category" in changes:
                changes["category_lower"] = changes["category"].lower()
            product = repository.update_product(product_id, changes)
        except DuplicateProductError as exc:
            raise _conflict(exc) from exc
        if product is None:
            raise _not_found()
        log.info(
            "Updated product id=%s fields=%s admin=%s",
            product_id,
            ",".join(sorted(payload.model_fields_set)),
            admin.id,
        )
        return product

    @router.delete(
        "/products/{product_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        response_class=Response,
    )
    def delete_product(
        product_id: str,
        admin: Principal = Depends(require_admin),
        repository: ProductRepository = Depends(get_repository),
    ) -> Response:
        if not repository.delete_product(product_id):
            raise _not_found()
        CATALOG_SIZE.set(repository.count())
        log.info("Deleted product id=%s admin=%s", product_id, admin.id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
