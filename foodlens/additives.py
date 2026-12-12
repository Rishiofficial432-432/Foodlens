import csv
import json
import re
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz, process, utils
from sqlalchemy import select
from sqlalchemy.orm import Session

from foodlens.models import Additive
from foodlens.schemas import FamilyProfile, LabelExtraction

CODE_PATTERN = re.compile(r"(?<![A-Z0-9])(?P<prefix>INS|E)\s*[- ]?\s*(?P<number>\d{3,4}[A-Z]?)(?!\d)", re.I)
RISK_LEVELS = {"unknown", "low", "moderate", "high"}
NUTRIENT_KEYS = {
    "energy_kcal": "energy_kcal",
    "protein_g": "protein_g",
    "carbohydrates_g": "carbohydrates_g",
    "total_sugars_g": "total_sugars_g",
    "added_sugars_g": "added_sugars_g",
    "total_fat_g": "total_fat_g",
    "saturated_fat_g": "saturated_fat_g",
    "trans_fat_g": "trans_fat_g",
    "dietary_fiber_g": "dietary_fiber_g",
    "sodium_mg": "sodium_mg",
}


def normalize_code(value: str) -> str | None:
    match = CODE_PATTERN.search(value.upper())
    if not match:
        return None
    return f"{'INS' if match.group('prefix').upper() == 'INS' else 'E'}-{match.group('number').upper()}"


def extract_codes(text: str | None) -> list[dict[str, str]]:
    if not text:
        return []
    found: dict[str, str] = {}
    for match in CODE_PATTERN.finditer(text):
        raw = match.group(0).strip()
        normalized = normalize_code(raw)
        if normalized:
            found.setdefault(normalized, raw)
    return [{"raw_text": raw, "normalized_code": code} for code, raw in found.items()]


def _record_data(row: dict[str, Any], source: str) -> dict[str, Any]:
    code = normalize_code(str(row.get("code", "")))
    name = str(row.get("name", "")).strip()
    if not code or not name:
        raise ValueError("Each additive record requires a valid code and non-empty name")
    risk = str(row.get("risk_level", "unknown")).strip().lower()
    if risk not in RISK_LEVELS:
        raise ValueError(f"Unsupported risk_level {risk!r} for {code}")
    synonyms = row.get("synonyms", [])
    if isinstance(synonyms, str):
        synonyms = [item.strip() for item in synonyms.split("|") if item.strip()]
    if not isinstance(synonyms, list) or not all(isinstance(item, str) for item in synonyms):
        raise ValueError(f"synonyms for {code} must be a list of strings")
    return {
        "code": code,
        "name": name,
        "synonyms_json": json.dumps(synonyms),
        "functional_class": row.get("functional_class") or None,
        "risk_level": risk,
        "vegetarian": _optional_bool(row.get("vegetarian")),
        "vegan": _optional_bool(row.get("vegan")),
        "halal": _optional_bool(row.get("halal")),
        "source": str(row.get("source") or source),
    }


def _optional_bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"true", "yes", "1"}:
        return True
    if normalized in {"false", "no", "0"}:
        return False
    raise ValueError(f"Expected a boolean value, received {value!r}")


def import_additives(session: Session, path: Path, file_format: str | None = None) -> int:
    source_format = (file_format or path.suffix.lstrip(".")).lower()
    if source_format == "json":
        rows = json.loads(path.read_text(encoding="utf-8"))
    elif source_format == "csv":
        with path.open(newline="", encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
    else:
        raise ValueError("Input must be a JSON array or CSV file")
    if not isinstance(rows, list):
        raise ValueError("JSON additive data must be an array of records")

    prepared = [_record_data(row, path.name) for row in rows]
    for values in prepared:
        record = session.get(Additive, values["code"])
        if record is None:
            session.add(Additive(**values))
        else:
            for key, value in values.items():
                setattr(record, key, value)
    session.commit()
    return len(prepared)


def _additive_index(session: Session) -> tuple[dict[str, Additive], dict[str, str]]:
    records = list(session.scalars(select(Additive)).all())
    by_code = {row.code: row for row in records}
    aliases: dict[str, str] = {}
    for row in records:
        aliases[row.name] = row.code
        for alias in json.loads(row.synonyms_json):
            aliases[alias] = row.code
    return by_code, aliases


def _match_additives(
    session: Session, product: LabelExtraction
) -> tuple[list[dict[str, Any]], list[str]]:
    by_code, aliases = _additive_index(session)
    printed_codes = product.additive_codes
    ingredients = product.ingredients_raw or ""
    all_codes = {
        item["normalized_code"]: item["raw_text"]
        for item in extract_codes(ingredients)
    }
    all_codes.update({item.normalized_code: item.raw_text for item in printed_codes})

    matches: list[dict[str, Any]] = []
    flags: list[str] = []
    for code, raw_text in all_codes.items():
        record = by_code.get(code)
        if record:
            matches.append({
                "code": code,
                "reference_found": True,
                "raw_text": raw_text,
                "name": record.name,
                "functional_class": record.functional_class,
                "risk_level": record.risk_level,
                "vegetarian": record.vegetarian,
                "vegan": record.vegan,
                "halal": record.halal,
                "matched_by": "code",
            })
            if record.risk_level == "high":
                flags.append(f"HIGH_RISK:{code}")
            elif record.risk_level == "moderate":
                flags.append(f"MODERATE_RISK:{code}")
        else:
            matches.append({
                "code": code,
                "reference_found": False,
                "raw_text": raw_text,
                "name": None,
                "functional_class": None,
                "risk_level": "unknown",
                "vegetarian": None,
                "vegan": None,
                "halal": None,
                "matched_by": "code",
            })

    if aliases and ingredients:
        alias_names = list(aliases)
        for ingredient in re.split(r"[,();]", ingredients):
            phrase = ingredient.strip()
            if len(phrase) < 4:
                continue
            result = process.extractOne(
                phrase,
                alias_names,
                scorer=fuzz.ratio,
                processor=utils.default_process,
                score_cutoff=94,
            )
            if result:
                alias, _, _ = result
                code = aliases[alias]
                if code not in all_codes and all(item["code"] != code for item in matches):
                    record = by_code[code]
                    matches.append({
                        "code": code,
                        "reference_found": True,
                        "raw_text": phrase,
                        "name": record.name,
                        "functional_class": record.functional_class,
                        "risk_level": record.risk_level,
                        "vegetarian": record.vegetarian,
                        "vegan": record.vegan,
                        "halal": record.halal,
                        "matched_by": "fuzzy_name",
                    })
    return matches, flags


def evaluate_product(
    session: Session,
    product: LabelExtraction,
    profiles: list[FamilyProfile],
) -> dict[str, Any]:
    additive_matches, additive_flags = _match_additives(session, product)
    declared = product.allergens.declared_allergens
    traces = product.allergens.trace_warnings
    nutrition = product.nutrition_facts.model_dump()
    members = []

    for profile in profiles:
        flags = list(additive_flags)
        conflicts = [
            item for item in declared
            if any(allergy.casefold() in item.casefold() or item.casefold() in allergy.casefold()
                   for allergy in profile.allergies)
        ]
        trace_conflicts = [
            item for item in traces
            if any(allergy.casefold() in item.casefold() or item.casefold() in allergy.casefold()
                   for allergy in profile.allergies)
        ]
        if conflicts:
            flags.append("ALLERGEN_ALERT")
        elif trace_conflicts:
            flags.append("TRACE_ALLERGEN_WARNING")
        elif profile.allergies:
            flags.append("ALLERGEN_DATA_INCOMPLETE")

        exceeded_limits = []
        for key, limit in profile.nutrition_limits.items():
            nutrition_key = NUTRIENT_KEYS.get(key)
            value = nutrition.get(nutrition_key) if nutrition_key else None
            if value is not None and value > limit:
                exceeded_limits.append({"nutrient": key, "value": value, "limit": limit})
        if exceeded_limits:
            flags.append("NUTRITION_LIMIT_EXCEEDED")

        for preference in profile.dietary_preferences:
            preference_key = preference.strip().lower()
            if preference_key not in {"vegetarian", "vegan", "halal"}:
                continue
            mark = product.product_metadata.dietary_mark
            if preference_key in {"vegetarian", "vegan"} and mark == "brown_non_veg":
                flags.append(f"DIETARY_CONFLICT:{preference_key}")
            conflicting = [
                match["code"]
                for match in additive_matches
                if match[preference_key] is False
            ]
            unknown = [
                match["code"]
                for match in additive_matches
                if match[preference_key] is None
            ]
            if conflicting:
                flags.append(f"DIETARY_CONFLICT:{preference_key}")
            elif unknown:
                flags.append(f"DIETARY_DATA_MISSING:{preference_key}")
            elif preference_key == "halal" or (
                preference_key == "vegan" and mark != "brown_non_veg"
            ) or (preference_key == "vegetarian" and mark == "unknown"):
                flags.append(f"DIETARY_DATA_MISSING:{preference_key}")

        if (
            "HIGH_RISK" in "|".join(flags)
            or "ALLERGEN_ALERT" in flags
            or any(flag.startswith("DIETARY_CONFLICT") for flag in flags)
        ):
            status = "avoid"
        elif "ALLERGEN_DATA_INCOMPLETE" in flags or any(
            flag.startswith("DIETARY_DATA_MISSING") for flag in flags
        ):
            status = "insufficient_data"
        elif flags:
            status = "moderate_limit"
        else:
            status = "no_flagged_conflict"

        members.append({
            "member_id": profile.id,
            "status": status,
            "flags": flags,
            "allergen_matches": conflicts,
            "trace_matches": trace_conflicts,
            "exceeded_limits": exceeded_limits,
            "reason": "Rule-based flags only; no flag is not a medical safety clearance.",
        })

    return {
        "additive_matches": additive_matches,
        "flags": sorted(set(additive_flags)),
        "family_results": members,
        "data_limitations": [
            "Additive results are limited to records loaded from licensed/approved source data.",
            "Fuzzy ingredient matches are suggestions and must be confirmed against the label.",
            "No flagged conflict is not equivalent to a safety guarantee.",
        ],
    }
