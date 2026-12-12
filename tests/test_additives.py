import json

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from foodlens.additives import evaluate_product, extract_codes, import_additives, normalize_code
from foodlens.database import Base
from foodlens.models import Additive
from foodlens.schemas import (
    AllergenInfo,
    AdditiveCode,
    FamilyProfile,
    LabelExtraction,
    NutritionFacts,
    ProductMetadata,
)


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine, Session(engine)


def test_normalizes_codes_and_extracts_deduplicated_codes():
    assert normalize_code("INS 330") == "INS-330"
    assert normalize_code("e621") == "E-621"
    assert normalize_code("not an additive") is None
    assert extract_codes("INS 330, E621 and INS-330") == [
        {"raw_text": "INS 330", "normalized_code": "INS-330"},
        {"raw_text": "E621", "normalized_code": "E-621"},
    ]


def test_import_and_evaluate_enforces_allergen_and_high_risk_flags(tmp_path):
    engine, session = _session()
    try:
        source = tmp_path / "additives.json"
        source.write_text(json.dumps([
            {
                "code": "INS 621",
                "name": "Monosodium glutamate",
                "synonyms": ["MSG"],
                "functional_class": "flavour enhancer",
                "risk_level": "high",
                "vegan": True,
            },
        ]))
        assert import_additives(session, source) == 1
        product = LabelExtraction(
            extraction_confidence=0.9,
            product_metadata=ProductMetadata(product_name="Soup"),
            nutrition_facts=NutritionFacts(basis="per_100g", sodium_mg=500),
            ingredients_raw="salt, monosodium glutamate (INS 621)",
            additive_codes=[AdditiveCode(raw_text="INS 621", normalized_code="INS-621")],
            allergens=AllergenInfo(declared_allergens=["milk"]),
        )
        result = evaluate_product(
            session,
            product,
            [FamilyProfile(id="child", name="Child", allergies=["milk"])],
        )
        assert result["flags"] == ["HIGH_RISK:INS-621"]
        assert result["family_results"][0]["status"] == "avoid"
        assert "ALLERGEN_ALERT" in result["family_results"][0]["flags"]
        assert result["additive_matches"][0]["matched_by"] == "code"
    finally:
        session.close()
        engine.dispose()


def test_missing_product_allergen_data_is_not_a_safety_clearance():
    engine, session = _session()
    try:
        product = LabelExtraction(
            extraction_confidence=0.5,
            product_metadata=ProductMetadata(),
            nutrition_facts=NutritionFacts(),
        )
        result = evaluate_product(
            session,
            product,
            [FamilyProfile(id="member", name="Member", allergies=["peanut"])],
        )
        assert result["family_results"][0]["status"] == "insufficient_data"
    finally:
        session.close()
        engine.dispose()


def test_fuzzy_names_are_suggestions_and_unknown_codes_remain_visible():
    engine, session = _session()
    try:
        session.add(Additive(
            code="INS-330",
            name="Citric acid",
            synonyms_json="[]",
            functional_class="acidity regulator",
            risk_level="unknown",
        ))
        session.commit()
        product = LabelExtraction(
            extraction_confidence=0.9,
            product_metadata=ProductMetadata(product_name="Drink"),
            nutrition_facts=NutritionFacts(basis="per_100g"),
            ingredients_raw="water, CITRIC ACID, INS 999",
        )
        result = evaluate_product(session, product, [])
        by_code = {item["code"]: item for item in result["additive_matches"]}
        assert by_code["INS-330"]["matched_by"] == "fuzzy_name"
        assert by_code["INS-999"]["reference_found"] is False
    finally:
        session.close()
        engine.dispose()
