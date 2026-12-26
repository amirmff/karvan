from datetime import datetime, timedelta, timezone
from typing import Any

# Fixed timestamps keep the seeded "newest" order deterministic across environments.
SEED_TIMESTAMP = datetime(2025, 10, 1, 9, 0, tzinfo=timezone.utc)

_SEED_ROWS: list[dict[str, Any]] = [
    {
        "id": "prd_linen_mat",
        "sku": "KAR-DESK-01",
        "name": "Washed Linen Desk Mat",
        "slug": "washed-linen-desk-mat",
        "description": (
            "Stonewashed linen with a stitched edge, sized 60 x 35 cm. "
            "Sits flat on a desk and rolls up when not in use."
        ),
        "category": "Desk",
        "price_cents": 3900,
        "stock": 40,
        "tags": ["linen", "desk mat", "workspace"],
    },
    {
        "id": "prd_walnut_stand",
        "sku": "KAR-DESK-02",
        "name": "Walnut Laptop Stand",
        "slug": "walnut-laptop-stand",
        "description": (
            "Solid walnut riser that lifts a laptop 12 cm off the desk. "
            "Felt pads underneath keep it from sliding."
        ),
        "category": "Desk",
        "price_cents": 8900,
        "stock": 18,
        "tags": ["walnut", "laptop stand", "wood"],
    },
    {
        "id": "prd_arc_lamp",
        "sku": "KAR-LIGHT-01",
        "name": "Arc Desk Lamp",
        "slug": "arc-desk-lamp",
        "description": (
            "Powder-coated steel arm with a 40 cm reach and a warm 2700 K bulb. "
            "Weighted base with an inline switch."
        ),
        "category": "Lighting",
        "price_cents": 12900,
        "stock": 12,
        "tags": ["lamp", "lighting", "desk"],
    },
    {
        "id": "prd_mech_keyboard",
        "sku": "KAR-PERIPH-01",
        "name": "Compact Mechanical Keyboard",
        "slug": "compact-mechanical-keyboard",
        "description": (
            "75% layout with hot-swappable tactile switches, a machined aluminium case "
            "and a braided USB-C cable."
        ),
        "category": "Peripherals",
        "price_cents": 15900,
        "stock": 15,
        "tags": ["keyboard", "mechanical", "desk"],
    },
    {
        "id": "prd_field_notes",
        "sku": "KAR-STAT-01",
        "name": "Field Notes Pocket Notebook",
        "slug": "field-notes-pocket-notebook",
        "description": (
            "48 pages of 90 gsm dot-grid paper in a staple-bound cover. "
            "9 x 14 cm, so it fits a jacket pocket."
        ),
        "category": "Stationery",
        "price_cents": 2400,
        "stock": 80,
        "tags": ["notebook", "paper", "pocket"],
    },
    {
        "id": "prd_espresso_cups",
        "sku": "KAR-KITCHEN-01",
        "name": "Espresso Cup Pair",
        "slug": "espresso-cup-pair",
        "description": (
            "Two 90 ml stoneware cups with thick walls and a matte glaze. Dishwasher safe."
        ),
        "category": "Kitchen",
        "price_cents": 2800,
        "stock": 35,
        "tags": ["espresso", "cups", "ceramic"],
    },
    {
        "id": "prd_cable_tray",
        "sku": "KAR-DESK-03",
        "name": "Under-Desk Cable Tray",
        "slug": "under-desk-cable-tray",
        "description": (
            "Stamped steel tray that screws under a desk to hold power strips and slack cables. "
            "60 cm wide, mounting screws included."
        ),
        "category": "Desk",
        "price_cents": 4500,
        "stock": 25,
        "tags": ["cable management", "desk", "steel"],
    },
    {
        "id": "prd_canvas_tote",
        "sku": "KAR-ACC-01",
        "name": "Heavy Canvas Tote",
        "slug": "heavy-canvas-tote",
        "description": (
            "16 oz cotton canvas with a boxed base and two inner pockets. "
            "Fits a 15-inch laptop or a week of groceries."
        ),
        "category": "Accessories",
        "price_cents": 3200,
        "stock": 50,
        "tags": ["tote", "canvas", "bag"],
    },
    {
        "id": "prd_fountain_pen",
        "sku": "KAR-STAT-02",
        "name": "Brass Fountain Pen",
        "slug": "brass-fountain-pen",
        "description": (
            "Solid brass barrel with a fine steel nib and a converter for bottled ink. "
            "The surface darkens with use."
        ),
        "category": "Stationery",
        "price_cents": 7400,
        "stock": 22,
        "tags": ["pen", "fountain pen", "brass"],
    },
    {
        "id": "prd_wool_throw",
        "sku": "KAR-HOME-01",
        "name": "Lambswool Throw",
        "slug": "lambswool-throw",
        "description": (
            "130 x 180 cm lambswool throw woven in a herringbone pattern, with fringed ends."
        ),
        "category": "Home",
        "price_cents": 9600,
        "stock": 10,
        "tags": ["wool", "throw", "blanket"],
    },
    {
        "id": "prd_planter",
        "sku": "KAR-HOME-02",
        "name": "Stoneware Planter",
        "slug": "stoneware-planter",
        "description": (
            "Matte stoneware pot with a drainage hole and matching saucer. "
            "14 cm across, for herbs and small succulents."
        ),
        "category": "Home",
        "price_cents": 3600,
        "stock": 30,
        "tags": ["planter", "ceramic", "plants"],
    },
    {
        "id": "prd_tumbler",
        "sku": "KAR-KITCHEN-02",
        "name": "Insulated Tumbler",
        "slug": "insulated-tumbler",
        "description": (
            "Double-wall stainless steel tumbler, 350 ml, with a slide lid and a "
            "powder-coated finish."
        ),
        "category": "Kitchen",
        "price_cents": 4100,
        "stock": 28,
        "tags": ["tumbler", "drinkware", "steel"],
    },
    {
        "id": "prd_reading_light",
        "sku": "KAR-LIGHT-02",
        "name": "Clip-On Reading Light",
        "slug": "clip-on-reading-light",
        "description": (
            "Rechargeable clip lamp with three brightness levels and a flexible neck. "
            "Runs up to 12 hours on the low setting."
        ),
        "category": "Lighting",
        "price_cents": 5400,
        "stock": 20,
        "tags": ["lamp", "reading light", "rechargeable"],
    },
    {
        "id": "prd_notebook_set",
        "sku": "KAR-STAT-03",
        "name": "Kraft Notebook Set",
        "slug": "kraft-notebook-set",
        "description": (
            "Three A5 notebooks with 64 pages of 100 gsm lined paper and sewn spines "
            "that open flat."
        ),
        "category": "Stationery",
        "price_cents": 3800,
        "stock": 45,
        "tags": ["notebook", "kraft", "paper"],
    },
    {
        "id": "prd_magazine_rack",
        "sku": "KAR-HOME-03",
        "name": "Oak Magazine Rack",
        "slug": "oak-magazine-rack",
        "description": (
            "Slatted oak rack that leans against a wall and holds magazines or records. 38 cm wide."
        ),
        "category": "Home",
        "price_cents": 6800,
        "stock": 14,
        "tags": ["magazine rack", "oak", "storage"],
    },
    {
        "id": "prd_candle",
        "sku": "KAR-HOME-04",
        "name": "Cedar and Vetiver Candle",
        "slug": "cedar-and-vetiver-candle",
        "description": (
            "Soy wax candle scented with cedarwood and vetiver, in an amber glass jar. "
            "Around 40 hours of burn time."
        ),
        "category": "Home",
        "price_cents": 3000,
        "stock": 40,
        "tags": ["candle", "cedar", "vetiver"],
    },
]


def _to_document(index: int, row: dict[str, Any]) -> dict[str, Any]:
    created_at = SEED_TIMESTAMP - timedelta(hours=index)
    return {
        "_id": row["id"],
        "sku": row["sku"],
        "name": row["name"],
        "name_lower": row["name"].lower(),
        "slug": row["slug"],
        "description": row["description"],
        "category": row["category"],
        "category_lower": row["category"].lower(),
        "price_cents": row["price_cents"],
        "currency": "USD",
        "stock": row["stock"],
        "tags": list(row["tags"]),
        "image_url": None,
        "created_at": created_at,
        "updated_at": created_at,
    }


SEED_PRODUCTS: tuple[dict[str, Any], ...] = tuple(
    _to_document(index, row) for index, row in enumerate(_SEED_ROWS)
)
