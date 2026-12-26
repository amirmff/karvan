from datetime import datetime, timedelta

import pytest

PRODUCT_FIELDS = {
    "id",
    "sku",
    "name",
    "slug",
    "description",
    "category",
    "price_cents",
    "currency",
    "stock",
    "tags",
    "image_url",
    "created_at",
    "updated_at",
}


def payload(**overrides):
    data = {
        "sku": "KAR-TEST-01",
        "name": "Test Desk Tray",
        "description": "A small tray for testing.",
        "category": "Desk",
        "price_cents": 1200,
        "stock": 5,
        "tags": ["test"],
    }
    data.update(overrides)
    return data


BASE_CREATE = payload()


def _without(*keys):
    return {key: value for key, value in BASE_CREATE.items() if key not in keys}


INVALID_CREATE_PAYLOADS = [
    pytest.param({}, id="empty-object"),
    pytest.param(_without("sku"), id="missing-sku"),
    pytest.param(_without("name"), id="missing-name"),
    pytest.param(_without("category"), id="missing-category"),
    pytest.param(_without("price_cents"), id="missing-price"),
    pytest.param(_without("stock"), id="missing-stock"),
    pytest.param({**BASE_CREATE, "sku": "AB"}, id="sku-too-short"),
    pytest.param({**BASE_CREATE, "sku": "K" * 33}, id="sku-too-long"),
    pytest.param({**BASE_CREATE, "name": "   "}, id="name-blank"),
    pytest.param({**BASE_CREATE, "name": "N" * 121}, id="name-too-long"),
    pytest.param({**BASE_CREATE, "description": "d" * 2001}, id="description-too-long"),
    pytest.param({**BASE_CREATE, "category": "   "}, id="category-blank"),
    pytest.param({**BASE_CREATE, "category": "C" * 61}, id="category-too-long"),
    pytest.param({**BASE_CREATE, "price_cents": -1}, id="price-negative"),
    pytest.param({**BASE_CREATE, "price_cents": "not-cents"}, id="price-not-integer"),
    pytest.param({**BASE_CREATE, "currency": "usd"}, id="currency-lowercase"),
    pytest.param({**BASE_CREATE, "currency": "US"}, id="currency-too-short"),
    pytest.param({**BASE_CREATE, "currency": "USDD"}, id="currency-too-long"),
    pytest.param({**BASE_CREATE, "stock": -1}, id="stock-negative"),
    pytest.param({**BASE_CREATE, "tags": "desk"}, id="tags-not-a-list"),
    pytest.param({**BASE_CREATE, "tags": [1, 2]}, id="tags-not-strings"),
    pytest.param({**BASE_CREATE, "image_url": "not-a-url"}, id="image-url-invalid"),
    pytest.param({**BASE_CREATE, "image_url": "ftp://example.com/a.jpg"}, id="image-url-scheme"),
    pytest.param({**BASE_CREATE, "slug": "Not A Slug"}, id="slug-uppercase"),
    pytest.param({**BASE_CREATE, "slug": "trailing-"}, id="slug-trailing-hyphen"),
    pytest.param({**BASE_CREATE, "slug": "double--hyphen"}, id="slug-double-hyphen"),
    pytest.param({**BASE_CREATE, "name": None}, id="name-null"),
    pytest.param({**BASE_CREATE, "sku": None}, id="sku-null"),
    pytest.param({**BASE_CREATE, "description": None}, id="description-null"),
    pytest.param({**BASE_CREATE, "category": None}, id="category-null"),
    pytest.param({**BASE_CREATE, "price_cents": None}, id="price-null"),
    pytest.param({**BASE_CREATE, "currency": None}, id="currency-null"),
    pytest.param({**BASE_CREATE, "stock": None}, id="stock-null"),
    pytest.param({**BASE_CREATE, "tags": None}, id="tags-null"),
]


INVALID_PATCH_PAYLOADS = [
    pytest.param({}, id="empty-object"),
    pytest.param({"unknown": "field"}, id="only-unknown-field"),
    pytest.param({"name": None}, id="name-null"),
    pytest.param({"sku": None}, id="sku-null"),
    pytest.param({"description": None}, id="description-null"),
    pytest.param({"category": None}, id="category-null"),
    pytest.param({"price_cents": None}, id="price-null"),
    pytest.param({"currency": None}, id="currency-null"),
    pytest.param({"stock": None}, id="stock-null"),
    pytest.param({"tags": None}, id="tags-null"),
    pytest.param({"name": "   "}, id="name-blank"),
    pytest.param({"sku": "AB"}, id="sku-too-short"),
    pytest.param({"price_cents": -5}, id="price-negative"),
    pytest.param({"stock": -1}, id="stock-negative"),
    pytest.param({"currency": "usd"}, id="currency-lowercase"),
    pytest.param({"slug": "Not A Slug"}, id="slug-invalid"),
    pytest.param({"image_url": "not-a-url"}, id="image-url-invalid"),
    pytest.param({"tags": "desk"}, id="tags-not-a-list"),
]


def test_admin_create_uses_defaults_and_auto_generates_slug(client, admin_headers):
    response = client.post("/products", json=payload(), headers=admin_headers)
    assert response.status_code == 201, response.text
    product = response.json()

    assert set(product) == PRODUCT_FIELDS
    assert product["id"].startswith("prd_")
    assert len(product["id"]) == 28
    assert "_id" not in product
    assert product["sku"] == "KAR-TEST-01"
    assert product["name"] == "Test Desk Tray"
    assert product["slug"] == "test-desk-tray"
    assert product["description"] == "A small tray for testing."
    assert product["category"] == "Desk"
    assert product["price_cents"] == 1200
    assert product["currency"] == "USD"
    assert product["stock"] == 5
    assert product["tags"] == ["test"]
    assert product["image_url"] is None
    assert product["created_at"] == product["updated_at"]
    created = datetime.fromisoformat(product["created_at"])
    assert created.tzinfo is not None
    assert created.utcoffset() == timedelta(0)

    assert client.get(f"/products/{product['id']}").json() == product
    assert client.get(f"/products/{product['slug']}").json() == product

    listing = client.get("/products").json()
    assert listing["total"] == 17
    assert listing["items"][0]["id"] == product["id"]

    minimal = client.post(
        "/products",
        json={
            "sku": "KAR-TEST-02",
            "name": "Café & Co. Desk Tray",
            "category": "Desk",
            "price_cents": 0,
            "stock": 0,
        },
        headers=admin_headers,
    )
    assert minimal.status_code == 201, minimal.text
    minimal_product = minimal.json()
    assert minimal_product["slug"] == "cafe-co-desk-tray"
    assert minimal_product["description"] == ""
    assert minimal_product["currency"] == "USD"
    assert minimal_product["tags"] == []
    assert minimal_product["image_url"] is None

    duplicate_name = client.post(
        "/products", json=payload(sku="KAR-TEST-03"), headers=admin_headers
    )
    assert duplicate_name.status_code == 201
    assert duplicate_name.json()["slug"] == "test-desk-tray-2"

    assert "karvan_catalog_products 19.0" in client.get("/metrics").text


def test_admin_create_accepts_all_fields_and_an_explicit_slug(client, admin_headers):
    body = {
        "sku": "KAR-TEST-10",
        "name": "Brass Letter Opener",
        "slug": "brass-letter-opener-custom",
        "description": "A slim brass opener with a rounded handle.",
        "category": "Stationery",
        "price_cents": 1900,
        "currency": "EUR",
        "stock": 0,
        "tags": [" Brass ", "desk"],
        "image_url": "https://cdn.karvan.example/img/opener.jpg",
    }
    response = client.post("/products", json=body, headers=admin_headers)
    assert response.status_code == 201, response.text
    product = response.json()
    assert product["slug"] == "brass-letter-opener-custom"
    assert product["description"] == "A slim brass opener with a rounded handle."
    assert product["category"] == "Stationery"
    assert product["price_cents"] == 1900
    assert product["currency"] == "EUR"
    assert product["stock"] == 0
    assert product["tags"] == ["Brass", "desk"]
    assert product["image_url"] == "https://cdn.karvan.example/img/opener.jpg"
    assert "_id" not in product

    assert client.get("/products/brass-letter-opener-custom").json() == product

    available = client.get("/products", params={"in_stock": "true", "limit": 100}).json()
    assert available["total"] == 16
    assert product["id"] not in [item["id"] for item in available["items"]]
    unavailable = client.get("/products", params={"in_stock": "false"}).json()
    assert [item["id"] for item in unavailable["items"]] == [product["id"]]


@pytest.mark.parametrize("body", INVALID_CREATE_PAYLOADS)
def test_create_validation_errors_return_422(client, admin_headers, body):
    response = client.post("/products", json=body, headers=admin_headers)
    assert response.status_code == 422, response.text
    assert client.get("/products", params={"limit": 100}).json()["total"] == 16


AUTH_CASES = [
    pytest.param("POST", "/products", payload(), id="create"),
    pytest.param("PATCH", "/products/prd_arc_lamp", {"price_cents": 100}, id="update"),
    pytest.param("DELETE", "/products/prd_arc_lamp", None, id="delete"),
]


@pytest.mark.parametrize(("method", "path", "body"), AUTH_CASES)
def test_write_endpoints_require_an_administrator(client, customer_headers, method, path, body):
    anonymous = client.request(method, path, json=body)
    assert anonymous.status_code == 401
    assert anonymous.json() == {"detail": "Authentication is required"}
    assert anonymous.headers.get("www-authenticate") == "Bearer"

    forbidden = client.request(method, path, json=body, headers=customer_headers)
    assert forbidden.status_code == 403
    assert forbidden.json() == {"detail": "Administrator access is required"}

    unchanged = client.get("/products/prd_arc_lamp").json()
    assert unchanged["price_cents"] == 12900
    assert client.get("/products", params={"limit": 100}).json()["total"] == 16


def test_tokens_must_be_valid_access_tokens(client, make_headers):
    headers_cases = [
        {"Authorization": "Bearer not-a-token"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {},
        make_headers("admin", secret="a-different-signing-secret-0123456789abcdef"),
        make_headers("admin", issuer="some-other-issuer"),
        make_headers("admin", token_type="refresh"),
        make_headers("admin", ttl_seconds=-5),
    ]
    for headers in headers_cases:
        response = client.post("/products", json=payload(), headers=headers)
        assert response.status_code == 401, headers
        assert response.headers.get("www-authenticate") == "Bearer"
    assert client.get("/products", params={"limit": 100}).json()["total"] == 16


def test_duplicate_sku_and_slug_are_rejected_with_409(client, admin_headers):
    duplicate_sku = client.post(
        "/products", json=payload(sku="KAR-DESK-01"), headers=admin_headers
    )
    assert duplicate_sku.status_code == 409
    assert duplicate_sku.json() == {"detail": "A product with this SKU already exists"}

    duplicate_slug = client.post(
        "/products",
        json=payload(sku="KAR-TEST-01", slug="arc-desk-lamp"),
        headers=admin_headers,
    )
    assert duplicate_slug.status_code == 409
    assert duplicate_slug.json() == {"detail": "A product with this slug already exists"}

    assert client.get("/products", params={"limit": 100}).json()["total"] == 16

    created = client.post("/products", json=payload(), headers=admin_headers)
    assert created.status_code == 201

    again_sku = client.post(
        "/products", json=payload(name="Another Name"), headers=admin_headers
    )
    assert again_sku.status_code == 409
    assert again_sku.json() == {"detail": "A product with this SKU already exists"}
    assert client.get("/products", params={"limit": 100}).json()["total"] == 17


def test_patch_updates_fields_and_timestamps(client, admin_headers):
    before = client.get("/products/prd_arc_lamp").json()
    changes = {
        "name": "Arc Task Lamp",
        "description": "Steel arm, 40 cm reach, warm bulb.",
        "price_cents": 11900,
        "stock": 0,
        "tags": ["lamp", "task light"],
        "currency": "EUR",
        "sku": "KAR-LIGHT-01-A",
    }
    response = client.patch("/products/prd_arc_lamp", json=changes, headers=admin_headers)
    assert response.status_code == 200, response.text
    updated = response.json()
    assert set(updated) == PRODUCT_FIELDS
    for field, value in changes.items():
        assert updated[field] == value, field
    assert updated["id"] == "prd_arc_lamp"
    assert updated["slug"] == before["slug"]
    assert updated["category"] == "Lighting"
    assert updated["created_at"] == before["created_at"]
    assert updated["updated_at"] > before["updated_at"]
    assert updated["updated_at"] == client.get("/products/prd_arc_lamp").json()["updated_at"]

    tagged = client.get("/products", params={"q": "task light"}).json()
    assert [item["id"] for item in tagged["items"]] == ["prd_arc_lamp"]

    by_name = client.get("/products", params={"sort": "name", "limit": 100}).json()["items"]
    assert by_name[0]["id"] == "prd_arc_lamp"

    with_image = client.patch(
        "/products/prd_arc_lamp",
        json={"image_url": "https://cdn.karvan.example/arc.jpg"},
        headers=admin_headers,
    )
    assert with_image.status_code == 200
    assert with_image.json()["image_url"] == "https://cdn.karvan.example/arc.jpg"

    cleared = client.patch(
        "/products/prd_arc_lamp", json={"image_url": None}, headers=admin_headers
    )
    assert cleared.status_code == 200
    assert cleared.json()["image_url"] is None


def test_patch_slug_can_be_replaced_or_regenerated(client, admin_headers):
    moved = client.patch(
        "/products/prd_walnut_stand", json={"slug": "walnut-riser"}, headers=admin_headers
    )
    assert moved.status_code == 200
    assert moved.json()["slug"] == "walnut-riser"
    assert client.get("/products/walnut-riser").status_code == 200
    assert client.get("/products/walnut-laptop-stand").status_code == 404

    regenerated = client.patch(
        "/products/prd_walnut_stand", json={"slug": None}, headers=admin_headers
    )
    assert regenerated.status_code == 200, regenerated.text
    assert regenerated.json()["slug"] == "walnut-laptop-stand"

    renamed = client.patch(
        "/products/prd_walnut_stand",
        json={"name": "Walnut Laptop Riser", "slug": None},
        headers=admin_headers,
    )
    assert renamed.status_code == 200
    assert renamed.json()["slug"] == "walnut-laptop-riser"
    assert client.get("/products/walnut-laptop-riser").status_code == 200

    blank = client.patch(
        "/products/prd_walnut_stand", json={"slug": "   "}, headers=admin_headers
    )
    assert blank.status_code == 200
    assert blank.json()["slug"] == "walnut-laptop-riser"

    conflict = client.patch(
        "/products/prd_walnut_stand", json={"slug": "arc-desk-lamp"}, headers=admin_headers
    )
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "A product with this slug already exists"}
    assert client.get("/products/prd_walnut_stand").json()["slug"] == "walnut-laptop-riser"

    same = client.patch(
        "/products/prd_walnut_stand", json={"slug": "walnut-laptop-riser"}, headers=admin_headers
    )
    assert same.status_code == 200
    assert same.json()["slug"] == "walnut-laptop-riser"


def test_patch_rejects_duplicate_sku(client, admin_headers):
    response = client.patch(
        "/products/prd_arc_lamp", json={"sku": "KAR-DESK-01"}, headers=admin_headers
    )
    assert response.status_code == 409
    assert response.json() == {"detail": "A product with this SKU already exists"}
    assert client.get("/products/prd_arc_lamp").json()["sku"] == "KAR-LIGHT-01"


@pytest.mark.parametrize("body", INVALID_PATCH_PAYLOADS)
def test_invalid_patch_payloads_return_422(client, admin_headers, body):
    response = client.patch("/products/prd_arc_lamp", json=body, headers=admin_headers)
    assert response.status_code == 422, response.text
    after = client.get("/products/prd_arc_lamp").json()
    assert after["name"] == "Arc Desk Lamp"
    assert after["price_cents"] == 12900
    assert after["slug"] == "arc-desk-lamp"
    assert after["sku"] == "KAR-LIGHT-01"


def test_patch_rejects_non_object_body(client, admin_headers):
    response = client.patch("/products/prd_arc_lamp", json=["name"], headers=admin_headers)
    assert response.status_code == 422


def test_patch_and_delete_unknown_product_return_404(client, admin_headers):
    patch = client.patch("/products/prd_missing", json={"name": "Nope"}, headers=admin_headers)
    assert patch.status_code == 404
    assert patch.json() == {"detail": "Product not found"}

    by_slug = client.patch(
        "/products/arc-desk-lamp", json={"name": "Nope"}, headers=admin_headers
    )
    assert by_slug.status_code == 404

    delete = client.delete("/products/prd_missing", headers=admin_headers)
    assert delete.status_code == 404
    assert delete.json() == {"detail": "Product not found"}


def test_delete_product_removes_it_and_updates_catalog(client, admin_headers):
    response = client.delete("/products/prd_canvas_tote", headers=admin_headers)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get("/products/prd_canvas_tote").status_code == 404
    assert client.get("/products/heavy-canvas-tote").status_code == 404

    listing = client.get("/products", params={"limit": 100}).json()
    assert listing["total"] == 15
    assert "prd_canvas_tote" not in [item["id"] for item in listing["items"]]

    counts = {entry["name"]: entry["product_count"] for entry in client.get("/categories").json()}
    assert "Accessories" not in counts
    assert sum(counts.values()) == 15

    again = client.delete("/products/prd_canvas_tote", headers=admin_headers)
    assert again.status_code == 404
    assert again.json() == {"detail": "Product not found"}
    assert "karvan_catalog_products 15.0" in client.get("/metrics").text


def test_categories_merge_case_variants_and_follow_updates(client, admin_headers):
    created = client.post(
        "/products",
        json=payload(sku="KAR-TEST-20", name="Test Desk Tray", category="desk"),
        headers=admin_headers,
    )
    assert created.status_code == 201

    categories = client.get("/categories").json()
    assert [entry["name"] for entry in categories] == [
        "Accessories",
        "Desk",
        "Home",
        "Kitchen",
        "Lighting",
        "Peripherals",
        "Stationery",
    ]
    counts = {entry["name"]: entry["product_count"] for entry in categories}
    assert counts["Desk"] == 4
    assert sum(counts.values()) == 17

    filtered = client.get("/products", params={"category": "DESK", "limit": 100}).json()
    assert filtered["total"] == 4
    assert filtered["items"][0]["id"] == created.json()["id"]

    moved = client.patch(
        "/products/prd_candle", json={"category": "Kitchen"}, headers=admin_headers
    )
    assert moved.status_code == 200
    counts = {entry["name"]: entry["product_count"] for entry in client.get("/categories").json()}
    assert counts["Home"] == 3
    assert counts["Kitchen"] == 3

    added = client.post(
        "/products",
        json=payload(sku="KAR-TEST-21", name="Canvas Tool Roll", category="Outdoor"),
        headers=admin_headers,
    )
    assert added.status_code == 201
    names = [entry["name"] for entry in client.get("/categories").json()]
    assert names == sorted(names, key=str.lower)
    assert names == [
        "Accessories",
        "Desk",
        "Home",
        "Kitchen",
        "Lighting",
        "Outdoor",
        "Peripherals",
        "Stationery",
    ]
