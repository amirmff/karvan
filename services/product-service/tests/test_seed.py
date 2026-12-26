import mongomock
from fastapi.testclient import TestClient

from product_service.main import create_app

REQUIRED_PRODUCTS = {
    "prd_linen_mat": (3900, 40),
    "prd_walnut_stand": (8900, 18),
    "prd_arc_lamp": (12900, 12),
    "prd_mech_keyboard": (15900, 15),
    "prd_field_notes": (2400, 80),
    "prd_espresso_cups": (2800, 35),
    "prd_cable_tray": (4500, 25),
    "prd_canvas_tote": (3200, 50),
    "prd_fountain_pen": (7400, 22),
    "prd_wool_throw": (9600, 10),
    "prd_planter": (3600, 30),
    "prd_tumbler": (4100, 28),
}

SEED_CATEGORIES = {
    "Desk",
    "Lighting",
    "Peripherals",
    "Stationery",
    "Kitchen",
    "Accessories",
    "Home",
}


def test_seed_contains_required_products_and_extras(client):
    body = client.get("/products", params={"limit": 100}).json()
    assert body["total"] == 16
    assert len(body["items"]) == 16

    by_id = {item["id"]: item for item in body["items"]}
    for product_id, (price_cents, stock) in REQUIRED_PRODUCTS.items():
        assert product_id in by_id, product_id
        assert by_id[product_id]["price_cents"] == price_cents
        assert by_id[product_id]["stock"] == stock

    extras = set(by_id) - set(REQUIRED_PRODUCTS)
    assert len(extras) >= 2
    assert len({item["sku"] for item in body["items"]}) == 16
    assert len({item["slug"] for item in body["items"]}) == 16
    assert {item["category"] for item in body["items"]} == SEED_CATEGORIES

    for product in body["items"]:
        assert product["sku"].startswith("KAR-")
        assert product["name"]
        assert product["description"]
        assert product["currency"] == "USD"
        assert product["price_cents"] >= 0
        assert product["stock"] > 0
        assert product["tags"]
        assert product["image_url"] is None
        assert product["created_at"] == product["updated_at"]


def test_seed_only_runs_when_collection_is_empty(settings):
    mongo_client = mongomock.MongoClient(tz_aware=True)

    with TestClient(create_app(settings, mongo_client=mongo_client)) as first:
        assert first.get("/products", params={"limit": 100}).json()["total"] == 16

    with TestClient(create_app(settings, mongo_client=mongo_client)) as second:
        assert second.get("/products", params={"limit": 100}).json()["total"] == 16
        assert second.get("/products/prd_arc_lamp").status_code == 200
        mongo_client[settings.mongo_db]["products"].delete_one({"_id": "prd_arc_lamp"})

    with TestClient(create_app(settings, mongo_client=mongo_client)) as third:
        assert third.get("/products", params={"limit": 100}).json()["total"] == 15
        assert third.get("/products/prd_arc_lamp").status_code == 404


def test_seed_catalog_can_be_disabled(empty_client):
    body = empty_client.get("/products").json()
    assert body == {"items": [], "page": 1, "limit": 20, "total": 0, "pages": 0}
    assert empty_client.get("/categories").json() == []
    assert empty_client.get("/ready").status_code == 200


def test_catalog_indexes_are_created(client, settings, mongo_client):
    info = mongo_client[settings.mongo_db]["products"].index_information()
    assert info["uniq_sku"]["unique"] is True
    assert info["uniq_sku"]["key"] == [("sku", 1)]
    assert info["uniq_slug"]["unique"] is True
    assert info["uniq_slug"]["key"] == [("slug", 1)]

    indexed_fields = {field for entry in info.values() for field, _ in entry["key"]}
    expected_fields = {
        "sku",
        "slug",
        "category",
        "category_lower",
        "price_cents",
        "created_at",
        "name_lower",
    }
    assert expected_fields <= indexed_fields
