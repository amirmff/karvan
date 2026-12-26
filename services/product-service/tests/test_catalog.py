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

SEED_IDS = [
    "prd_linen_mat",
    "prd_walnut_stand",
    "prd_arc_lamp",
    "prd_mech_keyboard",
    "prd_field_notes",
    "prd_espresso_cups",
    "prd_cable_tray",
    "prd_canvas_tote",
    "prd_fountain_pen",
    "prd_wool_throw",
    "prd_planter",
    "prd_tumbler",
    "prd_reading_light",
    "prd_notebook_set",
    "prd_magazine_rack",
    "prd_candle",
]


def test_list_defaults_to_newest_first(client):
    response = client.get("/products")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "page", "limit", "total", "pages"}
    assert body["page"] == 1
    assert body["limit"] == 20
    assert body["total"] == 16
    assert body["pages"] == 1
    assert [item["id"] for item in body["items"]] == SEED_IDS

    first = body["items"][0]
    assert set(first) == PRODUCT_FIELDS
    assert first["id"] == "prd_linen_mat"
    assert first["sku"] == "KAR-DESK-01"
    assert first["slug"] == "washed-linen-desk-mat"
    assert first["name"] == "Washed Linen Desk Mat"
    assert first["category"] == "Desk"
    assert first["price_cents"] == 3900
    assert first["currency"] == "USD"
    assert first["stock"] == 40
    assert first["image_url"] is None
    assert "_id" not in first

    for field in ("created_at", "updated_at"):
        parsed = datetime.fromisoformat(first[field])
        assert parsed.tzinfo is not None
        assert parsed.utcoffset() == timedelta(0)


def test_pagination_slices_results_and_reports_pages(client):
    page_two = client.get("/products", params={"page": 2, "limit": 5}).json()
    assert [item["id"] for item in page_two["items"]] == SEED_IDS[5:10]
    assert page_two["page"] == 2
    assert page_two["limit"] == 5
    assert page_two["total"] == 16
    assert page_two["pages"] == 4

    last = client.get("/products", params={"page": 4, "limit": 5}).json()
    assert [item["id"] for item in last["items"]] == SEED_IDS[15:]

    beyond = client.get("/products", params={"page": 5, "limit": 5}).json()
    assert beyond["items"] == []
    assert beyond["page"] == 5
    assert beyond["total"] == 16
    assert beyond["pages"] == 4

    largest = client.get("/products", params={"limit": 100}).json()
    assert len(largest["items"]) == 16
    assert largest["pages"] == 1


def test_empty_search_result_has_zero_pages(client):
    body = client.get("/products", params={"q": "no-such-thing-anywhere"}).json()
    assert body == {"items": [], "page": 1, "limit": 20, "total": 0, "pages": 0}


@pytest.mark.parametrize(
    ("q", "expected_ids"),
    [
        ("herringbone", ["prd_wool_throw"]),
        ("walnut", ["prd_walnut_stand"]),
        ("clip", ["prd_reading_light"]),
        ("CERAMIC", ["prd_espresso_cups", "prd_planter"]),
        ("stationery", ["prd_field_notes", "prd_fountain_pen", "prd_notebook_set"]),
        ("fountain pen", ["prd_fountain_pen"]),
        ("kettle", []),
    ],
)
def test_search_matches_substrings_across_fields(client, q, expected_ids):
    body = client.get("/products", params={"q": q, "limit": 100}).json()
    assert [item["id"] for item in body["items"]] == expected_ids
    assert body["total"] == len(expected_ids)


def test_blank_search_is_ignored(client):
    body = client.get("/products", params={"q": "   "}).json()
    assert body["total"] == 16


@pytest.mark.parametrize("q", ["(", ".*", "[", "C++", "(?i)lamp", "\\"])
def test_search_treats_regex_characters_literally(client, q):
    response = client.get("/products", params={"q": q, "limit": 100})
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_search_handles_punctuation_in_terms(client):
    body = client.get("/products", params={"q": "USB-C"}).json()
    assert [item["id"] for item in body["items"]] == ["prd_mech_keyboard"]


@pytest.mark.parametrize(
    ("category", "expected_ids"),
    [
        ("Desk", ["prd_linen_mat", "prd_walnut_stand", "prd_cable_tray"]),
        ("desk", ["prd_linen_mat", "prd_walnut_stand", "prd_cable_tray"]),
        ("LIGHTING", ["prd_arc_lamp", "prd_reading_light"]),
        ("  Kitchen ", ["prd_espresso_cups", "prd_tumbler"]),
    ],
)
def test_category_filter_is_exact_and_case_insensitive(client, category, expected_ids):
    body = client.get("/products", params={"category": category, "limit": 100}).json()
    assert [item["id"] for item in body["items"]] == expected_ids
    assert body["total"] == len(expected_ids)
    assert body["pages"] == 1


def test_unknown_category_returns_empty_page(client):
    body = client.get("/products", params={"category": "Garden"}).json()
    assert body == {"items": [], "page": 1, "limit": 20, "total": 0, "pages": 0}


def test_price_range_is_inclusive(client):
    body = client.get(
        "/products",
        params={"min_price": 3200, "max_price": 4100, "sort": "price_asc"},
    ).json()
    assert [item["id"] for item in body["items"]] == [
        "prd_canvas_tote",
        "prd_planter",
        "prd_notebook_set",
        "prd_linen_mat",
        "prd_tumbler",
    ]
    assert [item["price_cents"] for item in body["items"]] == [3200, 3600, 3800, 3900, 4100]
    assert body["total"] == 5
    assert body["pages"] == 1


def test_open_ended_and_inverted_price_ranges(client):
    cheapest = client.get("/products", params={"max_price": 2400}).json()
    assert [item["id"] for item in cheapest["items"]] == ["prd_field_notes"]

    priciest = client.get("/products", params={"min_price": 15000}).json()
    assert [item["id"] for item in priciest["items"]] == ["prd_mech_keyboard"]

    none = client.get("/products", params={"min_price": 20000}).json()
    assert none["items"] == []
    assert none["total"] == 0
    assert none["pages"] == 0

    inverted = client.get("/products", params={"min_price": 9000, "max_price": 3000}).json()
    assert inverted["items"] == []
    assert inverted["total"] == 0


def test_sort_options(client):
    price_asc = client.get("/products", params={"sort": "price_asc", "limit": 100}).json()["items"]
    prices = [item["price_cents"] for item in price_asc]
    assert prices == sorted(prices)
    assert price_asc[0]["id"] == "prd_field_notes"
    assert price_asc[-1]["id"] == "prd_mech_keyboard"

    price_desc = client.get(
        "/products", params={"sort": "price_desc", "limit": 100}
    ).json()["items"]
    prices = [item["price_cents"] for item in price_desc]
    assert prices == sorted(prices, reverse=True)
    assert price_desc[0]["id"] == "prd_mech_keyboard"
    assert price_desc[-1]["id"] == "prd_field_notes"

    by_name = client.get("/products", params={"sort": "name", "limit": 100}).json()["items"]
    names = [item["name"] for item in by_name]
    assert names == sorted(names, key=str.lower)
    assert names[0] == "Arc Desk Lamp"
    assert names[-1] == "Washed Linen Desk Mat"


def test_in_stock_filter(client, admin_headers):
    in_stock = client.get("/products", params={"in_stock": "true", "limit": 100}).json()
    assert in_stock["total"] == 16

    out_of_stock = client.get("/products", params={"in_stock": "false"}).json()
    assert out_of_stock["items"] == []
    assert out_of_stock["total"] == 0

    patched = client.patch("/products/prd_field_notes", json={"stock": 0}, headers=admin_headers)
    assert patched.status_code == 200

    out_of_stock = client.get("/products", params={"in_stock": "false"}).json()
    assert [item["id"] for item in out_of_stock["items"]] == ["prd_field_notes"]

    in_stock = client.get("/products", params={"in_stock": "true", "limit": 100}).json()
    assert in_stock["total"] == 15
    assert "prd_field_notes" not in [item["id"] for item in in_stock["items"]]


def test_combined_filters_are_anded(client):
    body = client.get(
        "/products",
        params={
            "q": "desk",
            "category": "desk",
            "min_price": 4000,
            "max_price": 9000,
            "in_stock": "true",
            "sort": "price_asc",
        },
    ).json()
    assert [item["id"] for item in body["items"]] == ["prd_cable_tray", "prd_walnut_stand"]
    assert body["total"] == 2

    notebooks = client.get(
        "/products",
        params={"q": "notebook", "category": "Stationery", "max_price": 4000},
    ).json()
    assert [item["id"] for item in notebooks["items"]] == ["prd_field_notes", "prd_notebook_set"]
    assert notebooks["total"] == 2


def test_get_product_by_id_and_slug_return_the_same_document(client):
    by_id = client.get("/products/prd_arc_lamp")
    by_slug = client.get("/products/arc-desk-lamp")
    assert by_id.status_code == 200
    assert by_slug.status_code == 200
    assert by_id.json() == by_slug.json()

    product = by_id.json()
    assert set(product) == PRODUCT_FIELDS
    assert product["id"] == "prd_arc_lamp"
    assert product["slug"] == "arc-desk-lamp"
    assert product["name"] == "Arc Desk Lamp"
    assert product["price_cents"] == 12900
    assert product["stock"] == 12


@pytest.mark.parametrize("key", ["prd_missing", "missing-slug", "PRD_ARC_LAMP"])
def test_unknown_product_returns_404(client, key):
    response = client.get(f"/products/{key}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}


def test_categories_are_sorted_and_counted(client):
    response = client.get("/categories")
    assert response.status_code == 200
    assert response.json() == [
        {"name": "Accessories", "product_count": 1},
        {"name": "Desk", "product_count": 3},
        {"name": "Home", "product_count": 4},
        {"name": "Kitchen", "product_count": 2},
        {"name": "Lighting", "product_count": 2},
        {"name": "Peripherals", "product_count": 1},
        {"name": "Stationery", "product_count": 3},
    ]


@pytest.mark.parametrize(
    "params",
    [
        {"page": 0},
        {"page": -1},
        {"page": "abc"},
        {"limit": 0},
        {"limit": 101},
        {"limit": "x"},
        {"sort": "popular"},
        {"min_price": -1},
        {"max_price": -10},
        {"min_price": "cheap"},
        {"in_stock": "maybe"},
    ],
)
def test_invalid_list_parameters_return_422(client, params):
    assert client.get("/products", params=params).status_code == 422
