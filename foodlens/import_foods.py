import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from foodlens.database import Base, SessionLocal, engine
from foodlens.models import NutritionFood


def _number(value: Any, field: str, food_id: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} for {food_id} must be numeric") from error
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{field} for {food_id} must be a finite non-negative number")
    return number


def _rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8"))
    elif path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
    else:
        raise ValueError("Nutrition data must be a JSON array or CSV file")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Nutrition data must contain an array of records")
    return rows


def import_foods(session: Session, path: Path) -> int:
    prepared = []
    seen: set[str] = set()
    for row in _rows(path):
        food_id = str(row.get("food_id", "")).strip()
        name = str(row.get("name", "")).strip()
        if not food_id or not name:
            raise ValueError("Each food record requires food_id and name")
        if food_id in seen:
            raise ValueError(f"Duplicate food_id {food_id!r} in input")
        seen.add(food_id)
        aliases = row.get("aliases", [])
        allergens = row.get("allergens", [])
        if isinstance(aliases, str):
            aliases = [item.strip() for item in aliases.split("|") if item.strip()]
        if isinstance(allergens, str):
            allergens = [item.strip() for item in allergens.split("|") if item.strip()]
        if not isinstance(aliases, list) or not all(isinstance(item, str) for item in aliases):
            raise ValueError(f"aliases for {food_id} must be a list of strings")
        if not isinstance(allergens, list) or not all(isinstance(item, str) for item in allergens):
            raise ValueError(f"allergens for {food_id} must be a list of strings")
        energy = _number(row.get("energy_kcal_per_100g"), "energy_kcal_per_100g", food_id)
        if energy is None:
            raise ValueError(f"energy_kcal_per_100g is required for {food_id}")
        prepared.append({
            "food_id": food_id,
            "name": name,
            "aliases_json": json.dumps(aliases),
            "energy_kcal_per_100g": energy,
            "protein_g_per_100g": _number(row.get("protein_g_per_100g"), "protein_g_per_100g", food_id),
            "carbohydrates_g_per_100g": _number(row.get("carbohydrates_g_per_100g"), "carbohydrates_g_per_100g", food_id),
            "fat_g_per_100g": _number(row.get("fat_g_per_100g"), "fat_g_per_100g", food_id),
            "allergens_json": json.dumps(allergens),
            "source": "IFCT",
            "source_version": str(row.get("source_version") or "").strip() or None,
        })

    for values in prepared:
        record = session.get(NutritionFood, values["food_id"])
        if record is None:
            session.add(NutritionFood(**values))
        else:
            for key, value in values.items():
                setattr(record, key, value)
    session.commit()
    return len(prepared)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import normalized IFCT nutrition data")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        count = import_foods(session, args.path)
    print(f"Imported {count} IFCT foods from {args.path}")


if __name__ == "__main__":
    main()
