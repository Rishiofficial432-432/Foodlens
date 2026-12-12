import json
import re
from typing import Any

import openfoodfacts
from sqlalchemy.orm import Session

from foodlens.config import settings
from foodlens.models import ProductCache

BARCODE_PATTERN = re.compile(r"^\d{8,14}$")
PRODUCT_FIELDS = [
    "code",
    "product_name",
    "brands",
    "ingredients_text",
    "ingredients",
    "allergens_tags",
    "traces_tags",
    "nutriments",
    "nutriscore_grade",
    "nova_group",
    "quantity",
    "image_url",
    "ecoscore_grade",
]


def normalize_product(raw: dict[str, Any]) -> dict[str, Any]:
    nutriments = raw.get("nutriments") or {}
    ingredients_text = raw.get("ingredients_text")
    allergens = raw.get("allergens_tags") or []
    traces = raw.get("traces_tags") or []
    return {
        "barcode": raw.get("code"),
        "product_name": raw.get("product_name"),
        "brands": raw.get("brands"),
        "ingredients_raw": ingredients_text,
        "ingredients": raw.get("ingredients") or [],
        "allergens": allergens,
        "trace_warnings": traces,
        "nutrition_facts": {
            "basis": "per_100g",
            "energy_kcal": nutriments.get("energy-kcal_100g"),
            "protein_g": nutriments.get("proteins_100g"),
            "carbohydrates_g": nutriments.get("carbohydrates_100g"),
            "total_sugars_g": nutriments.get("sugars_100g"),
            "total_fat_g": nutriments.get("fat_100g"),
            "saturated_fat_g": nutriments.get("saturated-fat_100g"),
            "trans_fat_g": nutriments.get("trans-fat_100g"),
            "dietary_fiber_g": nutriments.get("fiber_100g"),
            "sodium_mg": (
                float(nutriments["sodium_100g"]) * 1000
                if nutriments.get("sodium_100g") is not None else None
            ),
        },
        "nutriscore_grade": raw.get("nutriscore_grade"),
        "nova_group": raw.get("nova_group"),
        "quantity": raw.get("quantity"),
        "image_url": raw.get("image_url"),
        "ecoscore_grade": raw.get("ecoscore_grade"),
    }


def get_product(session: Session, barcode: str) -> dict[str, Any] | None:
    if not BARCODE_PATTERN.fullmatch(barcode):
        raise ValueError("Barcode must contain 8 to 14 digits")
    cached = session.get(ProductCache, barcode)
    if cached:
        return json.loads(cached.payload_json)

    api = openfoodfacts.API(user_agent=settings.openfoodfacts_user_agent)
    product = api.product.get(barcode, fields=PRODUCT_FIELDS)
    if not product:
        return None
    normalized = normalize_product(product)
    session.add(ProductCache(barcode=barcode, payload_json=json.dumps(normalized)))
    session.commit()
    return normalized
