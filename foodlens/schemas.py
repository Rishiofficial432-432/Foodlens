from typing import Literal
import re
import math

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class NutritionFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basis: Literal["per_100g", "per_100ml", "per_serving"] | None = None
    serving_size_g: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    energy_kcal: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    protein_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    carbohydrates_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    total_sugars_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    added_sugars_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    total_fat_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    saturated_fat_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    trans_fat_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    dietary_fiber_g: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    sodium_mg: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ProductMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_name: str | None = None
    brand: str | None = None
    dietary_mark: Literal["green_veg", "brown_non_veg", "unknown"] = "unknown"
    fssai_license: str | None = None


class AdditiveCode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    raw_text: str
    normalized_code: str
    functional_class_printed: str | None = None

    @field_validator("normalized_code")
    @classmethod
    def normalize_printed_code(cls, value: str) -> str:
        normalized = value.upper()
        if not re.fullmatch(r"(?:INS|E)-\d{3,4}[A-Z]?", normalized):
            raise ValueError("normalized_code must use INS-### or E-### format")
        return normalized

    @model_validator(mode="after")
    def code_matches_raw_text(self):
        match = re.search(r"(?<![A-Z0-9])(INS|E)\s*[- ]?\s*(\d{3,4}[A-Z]?)(?!\d)", self.raw_text, re.I)
        if not match:
            raise ValueError("raw_text must contain an INS or E-number")
        prefix = "INS" if match.group(1).upper() == "INS" else "E"
        expected = f"{prefix}-{match.group(2).upper()}"
        if expected != self.normalized_code:
            raise ValueError("normalized_code must match raw_text")
        return self


class AllergenInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declared_allergens: list[str] = Field(default_factory=list)
    trace_warnings: list[str] = Field(default_factory=list)


class LabelExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    extraction_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    product_metadata: ProductMetadata
    nutrition_facts: NutritionFacts
    ingredients_raw: str | None = None
    ingredients_list: list[str] = Field(default_factory=list)
    additive_codes: list[AdditiveCode] = Field(default_factory=list)
    allergens: AllergenInfo = Field(default_factory=AllergenInfo)
    unreadable_fields: list[str] = Field(default_factory=list)


class FamilyProfile(BaseModel):
    id: str
    name: str
    conditions: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    dietary_preferences: list[str] = Field(default_factory=list)
    nutrition_limits: dict[str, float] = Field(default_factory=dict)

    @field_validator("nutrition_limits")
    @classmethod
    def validate_nutrition_limits(cls, values: dict[str, float]) -> dict[str, float]:
        supported = {
            "energy_kcal",
            "protein_g",
            "carbohydrates_g",
            "total_sugars_g",
            "added_sugars_g",
            "total_fat_g",
            "saturated_fat_g",
            "trans_fat_g",
            "dietary_fiber_g",
            "sodium_mg",
        }
        unknown = set(values) - supported
        if unknown:
            raise ValueError(f"Unsupported nutrition limit fields: {', '.join(sorted(unknown))}")
        if any(not math.isfinite(value) or value < 0 for value in values.values()):
            raise ValueError("Nutrition limits must be finite and non-negative")
        return values


class ProductEvaluationRequest(BaseModel):
    product: LabelExtraction
    family_profiles: list[FamilyProfile] = Field(default_factory=list)
    overall_score: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)


class DiaryEntryInput(BaseModel):
    product_name: str = Field(min_length=1, max_length=255)
    quantity_g: float = Field(gt=0)
    energy_kcal: float | None = Field(default=None, ge=0)
    protein_g: float | None = Field(default=None, ge=0)
    carbohydrates_g: float | None = Field(default=None, ge=0)
    total_fat_g: float | None = Field(default=None, ge=0)


CoachVerdict = Literal["Safe", "Moderate / Limit", "Avoid"]


class MemberAdvice(BaseModel):
    member_id: str
    status: CoachVerdict
    reason: str


class FamilyAdvice(BaseModel):
    family_member_verdicts: list[MemberAdvice]
    additive_breakdown: list[str] = Field(max_length=3)
    actionable_swap: str | None
    disclaimer: str
