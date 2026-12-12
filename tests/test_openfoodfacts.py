from foodlens.openfoodfacts import normalize_product


def test_openfoodfacts_normalizes_per_100g_nutrients_and_sodium():
    product = normalize_product({
        "code": "12345678",
        "product_name": "Example",
        "nutriments": {
            "energy-kcal_100g": 250,
            "proteins_100g": 8,
            "sodium_100g": 0.4,
        },
    })
    assert product["nutrition_facts"]["basis"] == "per_100g"
    assert product["nutrition_facts"]["energy_kcal"] == 250
    assert product["nutrition_facts"]["sodium_mg"] == 400
