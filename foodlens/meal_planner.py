import json
from typing import Any, Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from foodlens.config import settings
from foodlens.external_ai import _post_structured
from foodlens.external_ai import _strict_schema
from foodlens.models import NutritionFood
from foodlens.prompts import FAMILY_COACH_PROMPT
from foodlens.schemas import FamilyProfile


class MealSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    food_id: str
    portion_g: float = Field(gt=0, le=2000, allow_inf_nan=False)


class PlannedMeal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    foods: list[MealSelection] = Field(min_length=1, max_length=8)


class PlannedDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=1, le=7)
    meals: list[PlannedMeal] = Field(min_length=3, max_length=6)


class WeeklyPlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[PlannedDay] = Field(min_length=7, max_length=7)


class WeeklyPlanRequest(BaseModel):
    ingredients: list[str] = Field(min_length=5, max_length=12)
    family_profiles: list[FamilyProfile] = Field(default_factory=list)
    daily_calorie_target: int = Field(gt=0, le=10000)
    data_sources: list[Literal["USDA", "IFCT"]] = Field(
        default_factory=lambda: ["USDA", "IFCT"], min_length=1
    )


class ExportFood(BaseModel):
    food_id: str
    source: Literal["USDA", "IFCT"]
    description: str
    portion_g: float = Field(gt=0, allow_inf_nan=False)
    energy_kcal: float = Field(ge=0, allow_inf_nan=False)


class ExportMeal(BaseModel):
    name: str
    foods: list[ExportFood] = Field(min_length=1)
    verified_energy_kcal: float = Field(ge=0, allow_inf_nan=False)


class ExportDay(BaseModel):
    day: int = Field(ge=1, le=7)
    meals: list[ExportMeal] = Field(min_length=3)
    verified_energy_kcal: float = Field(ge=0, allow_inf_nan=False)


class MealPlanExportRequest(BaseModel):
    daily_calorie_target: int = Field(gt=0, le=10000)
    days: list[ExportDay] = Field(min_length=7, max_length=7)

    @model_validator(mode="after")
    def require_all_days(self):
        if {day.day for day in self.days} != set(range(1, 8)):
            raise ValueError("Meal plan export requires exactly days 1 through 7")
        return self


async def _search_usda(term: str) -> list[dict[str, Any]]:
    if not settings.usda_api_key:
        raise HTTPException(status_code=503, detail="USDA FoodData Central API key is not configured")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(
                "https://api.nal.usda.gov/fdc/v1/foods/search",
                params={
                    "api_key": settings.usda_api_key,
                    "query": term,
                    "dataType": ["Foundation", "SR Legacy"],
                    "pageSize": 10,
                },
            )
            response.raise_for_status()
            return response.json().get("foods", [])
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="USDA FoodData Central lookup failed") from error


def _nutrient(food: dict[str, Any], names: set[str]) -> float | None:
    for nutrient in food.get("foodNutrients", []):
        if nutrient.get("nutrientName") in names:
            try:
                return float(nutrient["value"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


def _energy_kcal(food: dict[str, Any]) -> float | None:
    for nutrient in food.get("foodNutrients", []):
        if nutrient.get("nutrientName") != "Energy":
            continue
        try:
            value = float(nutrient["value"])
        except (KeyError, TypeError, ValueError):
            return None
        unit = str(nutrient.get("unitName", "kcal")).strip().casefold()
        if unit in {"kcal", "calorie", "calories", ""}:
            return value
        if unit in {"kj", "kilojoule", "kilojoules"}:
            return value / 4.184
        return None
    return None


async def create_weekly_plan(request: WeeklyPlanRequest, session: Session) -> dict[str, Any]:
    if not settings.coach_base_url or not settings.coach_model:
        raise HTTPException(status_code=503, detail="Nutrition coach provider is not configured")

    candidates: dict[str, dict[str, Any]] = {}
    allergy_terms = {
        allergy.casefold().strip()
        for profile in request.family_profiles
        for allergy in profile.allergies
        if allergy.strip()
    }
    terms = list(dict.fromkeys(item.strip() for item in request.ingredients if item.strip()))
    if "IFCT" in request.data_sources:
        local_foods = session.scalars(select(NutritionFood)).all()
        for food in local_foods:
            aliases = json.loads(food.aliases_json)
            if not any(
                term.casefold() in food.name.casefold()
                or any(term.casefold() == alias.casefold() for alias in aliases)
                for term in terms
            ):
                continue
            description = food.name
            source_allergens = json.loads(food.allergens_json)
            if any(
                allergy in description.casefold()
                or any(allergy in item.casefold() for item in source_allergens)
                for allergy in allergy_terms
            ):
                continue
            food_id = f"IFCT:{food.food_id}"
            candidates[food_id] = {
                "food_id": food_id,
                "source": "IFCT",
                "source_version": food.source_version,
                "description": description,
                "energy_kcal_per_100g": food.energy_kcal_per_100g,
                "protein_g_per_100g": food.protein_g_per_100g,
                "carbohydrates_g_per_100g": food.carbohydrates_g_per_100g,
                "fat_g_per_100g": food.fat_g_per_100g,
            }

    if "USDA" in request.data_sources and settings.usda_api_key:
        for term in terms:
            for food in await _search_usda(term):
                fdc_id = food.get("fdcId")
                description = str(food.get("description") or "")
                if not fdc_id or any(term in description.casefold() for term in allergy_terms):
                    continue
                food_id = f"USDA:{fdc_id}"
                candidates[food_id] = {
                    "food_id": food_id,
                    "source": "USDA",
                    "description": description,
                    "data_type": food.get("dataType"),
                    "energy_kcal_per_100g": _energy_kcal(food),
                    "protein_g_per_100g": _nutrient(food, {"Protein"}),
                    "carbohydrates_g_per_100g": _nutrient(food, {"Carbohydrate, by difference"}),
                    "fat_g_per_100g": _nutrient(food, {"Total lipid (fat)"}),
                }
    elif "USDA" in request.data_sources and not candidates:
        raise HTTPException(
            status_code=503,
            detail="Configure USDA FoodData Central or import IFCT data to build a meal plan",
        )
    if not candidates:
        raise HTTPException(
            status_code=404,
            detail="No foods matched the requested ingredients and name-based allergy filters",
        )

    schema = _strict_schema(WeeklyPlanDraft)
    headers = {"Authorization": f"Bearer {settings.coach_api_key}"} if settings.coach_api_key else {}
    payload = {
        "model": settings.coach_model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": (
                FAMILY_COACH_PROMPT
                + " Create a 7-day meal plan using only the supplied verified food IDs. "
                  "Each day must have at least three meals. Food nutrients are per 100 g; "
                  "portions are grams. Aim for the supplied daily energy target. Do not make "
                  "clinical claims or treat food-name allergy filtering as a complete allergy check."
            )},
            {"role": "user", "content": json.dumps({
                "daily_calorie_target": request.daily_calorie_target,
                "family_profiles": [profile.model_dump(mode="json") for profile in request.family_profiles],
                "verified_foods": list(candidates.values()),
            })},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "weekly_meal_plan", "strict": True, "schema": schema},
        },
    }
    draft = await _post_structured(
        f"{settings.coach_base_url.rstrip('/')}/chat/completions",
        headers,
        payload,
        WeeklyPlanDraft,
    )
    if {day.day for day in draft.days} != set(range(1, 8)):
        raise HTTPException(status_code=502, detail="Meal plan must include exactly days 1 through 7")

    result_days = []
    for day in sorted(draft.days, key=lambda item: item.day):
        meals = []
        for meal in day.meals:
            verified_foods = []
            total_kcal = 0.0
            for selection in meal.foods:
                food = candidates.get(selection.food_id)
                if food is None:
                    raise HTTPException(status_code=502, detail="Meal plan used an unverified food")
                energy = food["energy_kcal_per_100g"]
                if energy is None:
                    raise HTTPException(status_code=502, detail="Meal plan used a food without verified energy data")
                kcal = energy * selection.portion_g / 100
                total_kcal += kcal
                verified_foods.append({
                    **food,
                    "portion_g": selection.portion_g,
                    "energy_kcal": round(kcal, 1),
                })
            meals.append({
                "name": meal.name,
                "foods": verified_foods,
                "verified_energy_kcal": round(total_kcal, 1),
            })
        daily_energy = round(sum(meal["verified_energy_kcal"] for meal in meals), 1)
        if abs(daily_energy - request.daily_calorie_target) > request.daily_calorie_target * 0.1:
            raise HTTPException(
                status_code=502,
                detail=f"Generated day {day.day} is outside 10% of the requested calorie target",
            )
        result_days.append({
            "day": day.day,
            "meals": meals,
            "verified_energy_kcal": daily_energy,
        })
    used_sources = {
        food["source"]
        for day in result_days
        for meal in day["meals"]
        for food in meal["foods"]
    }
    return {
        "daily_calorie_target": request.daily_calorie_target,
        "days": result_days,
        "data_sources": sorted(used_sources),
        "disclaimer": (
            "Energy is recalculated from USDA FoodData Central or imported IFCT values. "
            "Allergy filtering checks available food names and imported records only "
            "and is not complete; plans are drafts, not medical advice."
        ),
    }
