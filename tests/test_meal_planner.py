import asyncio

from fastapi import HTTPException
import pytest

from foodlens import meal_planner
from foodlens.meal_planner import _energy_kcal
from foodlens.meal_planner import (
    MealSelection,
    PlannedDay,
    PlannedMeal,
    WeeklyPlanDraft,
    WeeklyPlanRequest,
)


def test_weekly_plan_uses_only_usda_foods_and_recalculates_energy(monkeypatch):
    async def search(_term):
        return [{
            "fdcId": 123,
            "description": "Example food",
            "dataType": "SR Legacy",
            "foodNutrients": [{"nutrientName": "Energy", "value": 200}],
        }]

    async def generate(*_args):
        return WeeklyPlanDraft(days=[
            PlannedDay(
                day=day,
                meals=[
                    PlannedMeal(
                        name=f"Meal {meal}",
                        foods=[MealSelection(food_id="USDA:123", portion_g=100)],
                    )
                    for meal in range(3)
                ],
            )
            for day in range(1, 8)
        ])

    monkeypatch.setattr(meal_planner.settings, "usda_api_key", "test-key")
    monkeypatch.setattr(meal_planner.settings, "coach_base_url", "https://example.test/v1")
    monkeypatch.setattr(meal_planner.settings, "coach_model", "test-model")
    monkeypatch.setattr(meal_planner, "_search_usda", search)
    monkeypatch.setattr(meal_planner, "_post_structured", generate)

    result = asyncio.run(create_plan())
    assert len(result["days"]) == 7
    assert result["days"][0]["verified_energy_kcal"] == 600
    assert result["days"][0]["meals"][0]["foods"][0]["energy_kcal"] == 200


async def create_plan():
    return await meal_planner.create_weekly_plan(WeeklyPlanRequest(
        ingredients=["oats", "rice", "lentils", "spinach", "yogurt"],
        daily_calorie_target=600,
        data_sources=["USDA"],
    ), session=None)


def test_weekly_plan_rejects_daily_calorie_total_outside_tolerance(monkeypatch):
    async def search(_term):
        return [{
            "fdcId": 123,
            "description": "Example food",
            "dataType": "SR Legacy",
            "foodNutrients": [{"nutrientName": "Energy", "value": 50}],
        }]

    async def generate(*_args):
        return WeeklyPlanDraft(days=[
            PlannedDay(
                day=day,
                meals=[
                    PlannedMeal(
                        name=f"Meal {meal}",
                        foods=[MealSelection(food_id="USDA:123", portion_g=100)],
                    )
                    for meal in range(3)
                ],
            )
            for day in range(1, 8)
        ])

    monkeypatch.setattr(meal_planner.settings, "usda_api_key", "test-key")
    monkeypatch.setattr(meal_planner.settings, "coach_base_url", "https://example.test/v1")
    monkeypatch.setattr(meal_planner.settings, "coach_model", "test-model")
    monkeypatch.setattr(meal_planner, "_search_usda", search)
    monkeypatch.setattr(meal_planner, "_post_structured", generate)

    try:
        asyncio.run(meal_planner.create_weekly_plan(WeeklyPlanRequest(
            ingredients=["oats", "rice", "lentils", "spinach", "yogurt"],
            daily_calorie_target=2000,
            data_sources=["USDA"],
        ), session=None))
    except HTTPException as error:
        assert error.status_code == 502
        assert "outside 10%" in error.detail
    else:
        raise AssertionError("Expected out-of-range meal plan to be rejected")


def test_usda_energy_is_converted_from_kilojoules():
    assert _energy_kcal({
        "foodNutrients": [{"nutrientName": "Energy", "value": 418.4, "unitName": "kJ"}],
    }) == pytest.approx(100)
