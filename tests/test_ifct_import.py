import asyncio
import json

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from foodlens import meal_planner
from foodlens.database import Base
from foodlens.import_foods import import_foods
from foodlens.meal_planner import (
    MealSelection,
    PlannedDay,
    PlannedMeal,
    WeeklyPlanDraft,
    WeeklyPlanRequest,
)


def test_imported_ifct_foods_are_available_to_weekly_planner(tmp_path, monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    source = tmp_path / "ifct.json"
    source.write_text(json.dumps([
        {
            "food_id": "rice",
            "name": "Rice, cooked",
            "aliases": ["cooked rice"],
            "energy_kcal_per_100g": 200,
            "protein_g_per_100g": 4,
        },
        {
            "food_id": "oats",
            "name": "Oats",
            "energy_kcal_per_100g": 200,
        },
        {
            "food_id": "lentils",
            "name": "Lentils",
            "energy_kcal_per_100g": 200,
        },
        {
            "food_id": "spinach",
            "name": "Spinach",
            "energy_kcal_per_100g": 200,
        },
        {
            "food_id": "yogurt",
            "name": "Yogurt",
            "energy_kcal_per_100g": 200,
        },
    ]))

    async def generate(*_args):
        return WeeklyPlanDraft(days=[
            PlannedDay(
                day=day,
                meals=[
                    PlannedMeal(
                        name=f"Meal {meal}",
                        foods=[MealSelection(food_id="IFCT:rice", portion_g=100)],
                    )
                    for meal in range(3)
                ],
            )
            for day in range(1, 8)
        ])

    monkeypatch.setattr(meal_planner.settings, "coach_base_url", "https://example.test/v1")
    monkeypatch.setattr(meal_planner.settings, "coach_model", "test-model")
    monkeypatch.setattr(meal_planner, "_post_structured", generate)
    try:
        with Session(engine) as session:
            assert import_foods(session, source) == 5
            result = asyncio.run(meal_planner.create_weekly_plan(
                WeeklyPlanRequest(
                    ingredients=["oats", "rice", "lentils", "spinach", "yogurt"],
                    daily_calorie_target=600,
                    data_sources=["IFCT"],
                ),
                session,
            ))
        assert result["data_sources"] == ["IFCT"]
        assert result["days"][0]["verified_energy_kcal"] == 600
    finally:
        engine.dispose()
