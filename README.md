# FoodLens

FoodLens is a starter implementation of the packaged-food scanning, deterministic
ingredient rules, family nutrition, and meal-planning flows. It consists of a FastAPI
backend and a Flutter mobile client.

## Run the API

```sh
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
cp .env.example .env
uvicorn foodlens.main:app --reload
```

The API starts with SQLite for local development. Set `FOODLENS_DATABASE_URL` to a
SQLAlchemy PostgreSQL URL and install the optional PostgreSQL driver with
`pip install -e '.[postgres]'` to use PostgreSQL (for example,
`postgresql+psycopg://user:password@host/foodlens`). Tables are created at startup.

Useful endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `GET /v1/products/barcode/{barcode}` | Open Food Facts barcode lookup and local cache |
| `POST /v1/labels/extract` | Label image extraction through a configured VLM |
| `POST /v1/products/evaluate` | Deterministic additive, allergen, and nutrition-limit rules |
| `POST /v1/family/advice` | Rule-constrained family explanation through a configured text model |
| `POST /v1/meal-plans/weekly` | USDA/IFCT-backed 7-day plan with server-recalculated calories |
| `POST /v1/meal-plans/export/{csv,pdf}` | Export a validated weekly plan |
| `GET/POST /v1/diary/{member_id}` | Daily intake log |
| `POST /v1/compare` | Compare 2-4 product nutrition payloads |

Interactive API documentation is available at `/docs`.

## Additive reference data

No third-party additive data is bundled. Obtain and review datasets under their own
licenses, normalize them to the following JSON array or equivalent CSV columns, then
load them into the configured database:

```json
[
  {
    "code": "INS 330",
    "name": "Citric acid",
    "synonyms": ["E330"],
    "functional_class": "acidity regulator",
    "risk_level": "unknown",
    "vegetarian": null,
    "vegan": null,
    "halal": null,
    "source": "dataset name and version"
  }
]
```

```sh
python -m foodlens.import_additives path/to/additives.json
```

Supported `risk_level` values are `unknown`, `low`, `moderate`, and `high`. The engine
only emits risk flags present in imported records; it does not invent a health verdict.
Code matches are exact. Fuzzy ingredient-name matches are suggestions and are returned
as `matched_by: fuzzy_name` for confirmation. Profile nutrition limits use the same
unit and per-serving basis as the product's supplied nutrition facts; the engine does
not convert between serving bases.

## IFCT food reference data

No IFCT table is bundled. Obtain and review a licensed IFCT dataset, normalize records
to this JSON format or matching CSV columns, and import it into the configured
database. Energy and macros must be expressed per 100 g; identify dataset provenance
in the import source records before deployment.

```json
[
  {
    "food_id": "ifct-food-id",
    "name": "Cooked rice",
    "aliases": ["rice, cooked"],
    "energy_kcal_per_100g": 130,
    "protein_g_per_100g": 2.7,
    "carbohydrates_g_per_100g": 28.2,
    "fat_g_per_100g": 0.3,
    "allergens": [],
    "source_version": "IFCT edition or release"
  }
]
```

```sh
python -m foodlens.import_foods path/to/ifct-foods.json
```

## External providers

Copy `.env.example` to `.env`. Configure `FOODLENS_OPENFOODFACTS_USER_AGENT` with a
real application contact. The barcode path uses the official `openfoodfacts` Python
SDK and caches returned product payloads in the configured database.

Label extraction and the family coach require OpenAI-compatible chat-completions
providers configured by `FOODLENS_VLM_*` and `FOODLENS_COACH_*`. The server validates
responses against strict JSON schemas. USDA meal plans require a FoodData Central API
key (`FOODLENS_USDA_API_KEY`); IFCT planning uses the imported local table. The server
limits planned foods to sourced results and recalculates meal/day energy from their
nutrient values. Meal-plan allergy filtering is data-limited and is not a safety check.
Missing provider configuration returns `503`; upstream failures are not represented as
successful results.

The label and coach outputs are informational, not medical advice. `overall_score` is
optional external input; FoodLens does not currently calculate a product score, and the
coach only suggests swaps when a verified score below 60 is supplied. A lack of matched
rules is not a safety clearance. The source data, allergen declarations, serving basis,
and individual health limits must be complete and verified for any real-world use.

## Flutter client

See [`mobile/README.md`](mobile/README.md) for native runner generation and setup. The
client includes barcode scanning, label photo upload, comparison, diary logging,
deterministic family flags, an on-device SQLite cache for previously scanned barcodes,
a weekly meal-plan request screen, and CSV/PDF sharing. On-device TFLite layout
detection weights are not bundled; label cropping currently depends on the configured
server VLM.

## Tests

```sh
pytest
```
