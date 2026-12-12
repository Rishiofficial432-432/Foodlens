from fastapi.testclient import TestClient

from foodlens import main
from foodlens.schemas import FamilyAdvice, MemberAdvice


def test_health_and_input_validation():
    with TestClient(main.app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/v1/products/barcode/not-a-barcode").status_code == 422
        assert client.post("/v1/compare", json=[]).status_code == 422
        response = client.post(
            "/v1/labels/extract",
            files={"image": ("label.jpg", b"not-an-image", "image/jpeg")},
        )
        assert response.status_code == 415


def test_family_advice_cannot_override_deterministic_allergen_alert(monkeypatch):
    async def unsafe_advice(_payload):
        return FamilyAdvice(
            family_member_verdicts=[
                MemberAdvice(member_id="child", status="Safe", reason="No issue found."),
                MemberAdvice(member_id="child", status="Safe", reason="Duplicate verdict."),
            ],
            additive_breakdown=[],
            actionable_swap="Choose a lower-sodium soup.",
            disclaimer="General information.",
        )

    monkeypatch.setattr(main, "generate_family_advice", unsafe_advice)
    with TestClient(main.app) as client:
        response = client.post("/v1/family/advice", json={
            "product": {
                "extraction_confidence": 1,
                "product_metadata": {},
                "nutrition_facts": {},
                "allergens": {"declared_allergens": ["milk"], "trace_warnings": []},
            },
            "family_profiles": [{
                "id": "child",
                "name": "Child",
                "allergies": ["milk"],
            }],
        })
    assert response.status_code == 200
    assert response.json()["family_member_verdicts"][0]["status"] == "Avoid"
    assert len(response.json()["family_member_verdicts"]) == 1
    assert response.json()["actionable_swap"] is None


def test_meal_plan_exports_csv_and_pdf_safely():
    plan = {
        "daily_calorie_target": 2000,
        "days": [
            {
                "day": day,
                "verified_energy_kcal": 1950,
                "meals": [
                    {
                        "name": f"Meal {meal}",
                        "verified_energy_kcal": 650,
                        "foods": [{
                            "food_id": "USDA:123",
                            "source": "USDA",
                            "description": "=FORMULA",
                            "portion_g": 100,
                            "energy_kcal": 650,
                        }],
                    }
                    for meal in range(3)
                ],
            }
            for day in range(1, 8)
        ],
    }
    with TestClient(main.app) as client:
        csv_response = client.post("/v1/meal-plans/export/csv", json=plan)
        pdf_response = client.post("/v1/meal-plans/export/pdf", json=plan)
        invalid_response = client.post(
            "/v1/meal-plans/export/csv",
            json={"daily_calorie_target": 2000, "days": plan["days"][:-1]},
        )
    assert csv_response.status_code == 200
    assert "'=FORMULA" in csv_response.text
    assert pdf_response.status_code == 200
    assert pdf_response.content.startswith(b"%PDF")
    assert invalid_response.status_code == 422
