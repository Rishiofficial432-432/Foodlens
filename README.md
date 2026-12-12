<div align="center">

![FoodLens - scan, understand, and compare packaged food](docs/assets/foodlens-banner.svg)

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![Flutter](https://img.shields.io/badge/Mobile-Flutter-02569B?logo=flutter&logoColor=white)
![Storage](https://img.shields.io/badge/Storage-SQLite%20%7C%20PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Project status](https://img.shields.io/badge/status-MVP%20%7C%20provider%20setup%20required-orange)

**Scan a packaged food. See what the label says. Check it against your family's needs.**

[Features](#what-it-does) | [Architecture](#architecture) | [Quick start](#quick-start) | [API](#api-at-a-glance) | [Limitations](#current-scope-and-limitations)

</div>

FoodLens is an early full-stack MVP for packaged-food lookup and nutrition planning. It
combines a **FastAPI** service with a **Flutter** client. Barcode results use the Open
Food Facts Python SDK; label images can be sent to a configured vision-language model;
and additive, allergen, and nutrition-limit checks stay deterministic on the server.

> **MVP notice:** this repository contains application code and data-import paths, not
> third-party nutrition datasets or model weights. See [Current scope and limitations](#current-scope-and-limitations)
> before deploying it.

## What it does

| Flow | Included |
|---|---|
| Barcode fast path | Open Food Facts lookup, normalized nutrition fields, server-side product cache |
| Label fallback | JPEG/PNG/WebP upload and strict structured extraction through an OpenAI-compatible VLM |
| Ingredient rules | Exact E-number/INS lookup, fuzzy name suggestions, allergen checks, explicit nutrition limits |
| Family advisor | Structured explanation with server-side enforcement of deterministic avoid flags |
| Food diary | Per-member intake entries persisted by the API |
| Product comparison | Compare 2-4 products while retaining their nutrition basis |
| Weekly planning | USDA FoodData Central search and optional imported IFCT foods; server-recalculated calories |
| Export | CSV and PDF meal-plan downloads |
| Mobile | Barcode camera, label photo, product comparison, diary, family checks, and local SQLite barcode cache |

## Architecture

```mermaid
flowchart LR
    subgraph Mobile["Flutter client"]
        App["Scan | compare | diary | plan"]
        Local[("SQLite product cache")]
        App <--> Local
    end

    App -->|"JSON / image upload"| API["FastAPI"]
    API --> SDK["Open Food Facts Python SDK"]
    SDK --> OFF["Open Food Facts"]
    API --> Rules["Deterministic rules"]
    Rules --> Additives[("Additive reference data")]
    Rules --> FoodData[("Imported IFCT table")]
    API --> VLM["Configured vision model"]
    API --> Coach["Configured text model"]
    API --> USDA["USDA FoodData Central"]
    API <--> DB[("SQLite or PostgreSQL")]
    Rules --> DB
    API --> Export["CSV / PDF export"]
```

### Scan and analysis flow

```mermaid
sequenceDiagram
    actor User
    participant Mobile as Flutter app
    participant API as FastAPI
    participant OFF as Open Food Facts
    participant Model as Configured VLM
    participant Rules as Rules engine

    User->>Mobile: Scan barcode
    Mobile->>API: GET /v1/products/barcode/{barcode}
    API->>OFF: SDK product lookup
    OFF-->>API: Product and nutrition data
    API-->>Mobile: Normalized product (cached)
    opt Barcode miss or label check
        User->>Mobile: Photograph label
        Mobile->>API: POST /v1/labels/extract
        API->>Model: Image + strict JSON schema
        Model-->>API: Structured label fields
        API-->>Mobile: Validated extraction
    end
    Mobile->>API: POST /v1/products/evaluate
    API->>Rules: Exact codes, allergens, explicit limits
    Rules-->>API: Matched records and flags
    API-->>Mobile: Results with data limitations
```

## Quick start

### Backend

Requires Python 3.11 or newer.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
cp .env.example .env
```

Set a real Open Food Facts user-agent contact in `.env`, then start the service:

```sh
uvicorn foodlens.main:app --reload
```

The local default is SQLite (`./foodlens.db`). To use PostgreSQL, install the optional
driver and set a SQLAlchemy URL:

```sh
pip install -e '.[postgres]'
# Example FOODLENS_DATABASE_URL:
# postgresql+psycopg://user:password@localhost/foodlens
```

OpenAPI/Swagger UI is at `http://127.0.0.1:8000/docs`; liveness is at
`http://127.0.0.1:8000/health`.

### Flutter client

The repository includes the Flutter package source. Generate Android/iOS runner
directories once, then fetch packages and run:

```sh
cd mobile
flutter create --project-name foodlens_mobile --platforms android,ios .
flutter pub get
flutter run
```

The default API URL targets the Android emulator (`10.0.2.2:8000`). For another device,
set the API URL explicitly:

```sh
flutter run --dart-define=FOODLENS_API_URL=http://<your-lan-host>:8000
```

More mobile setup notes are in [`mobile/README.md`](mobile/README.md).

## Configuration

Copy `.env.example` to `.env`. Provider settings are optional for local startup; an
endpoint that needs an unconfigured provider returns `503`.

| Variable | Used by | Notes |
|---|---|---|
| `FOODLENS_DATABASE_URL` | SQLAlchemy | Defaults to local SQLite |
| `FOODLENS_OPENFOODFACTS_USER_AGENT` | Barcode lookup | Use an identifiable app name and real contact |
| `FOODLENS_VLM_BASE_URL` / `FOODLENS_VLM_MODEL` | Label extraction | OpenAI-compatible chat-completions base URL and model |
| `FOODLENS_VLM_API_KEY` | Label extraction | Optional for local providers |
| `FOODLENS_COACH_BASE_URL` / `FOODLENS_COACH_MODEL` | Family advisor and meal plans | OpenAI-compatible chat-completions base URL and model |
| `FOODLENS_COACH_API_KEY` | Family advisor and meal plans | Optional for local providers |
| `FOODLENS_USDA_API_KEY` | USDA search | Required when planning from USDA rather than imported IFCT data |

The model endpoints must support JSON-schema structured outputs. The service validates
the returned JSON against Pydantic schemas and does not treat provider failures as
successful results.

## Load reference data

FoodLens does not bundle these datasets. Review each dataset's license, provenance, and
field meanings before normalization and import.

### Additive reference

Prepare a JSON array or CSV with these fields. `risk_level` must be one of
`unknown`, `low`, `moderate`, or `high`; unknown flags are not inferred.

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

Codes are matched exactly after normalization (for example `INS-330` and `E-621`).
Fuzzy ingredient-name matches are returned as suggestions (`matched_by: fuzzy_name`)
and should be confirmed against the package. Nutrition limits supplied in a family
profile must use the product's supplied nutrient units and serving basis; FoodLens does
not convert thresholds between bases.

### IFCT nutrition reference

Prepare a JSON array or CSV with energy and macros per 100 g. Preserve the dataset
edition in `source_version`.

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

When imported IFCT data is available, weekly plans can use it without a USDA key. USDA
and IFCT energy values are recalculated from per-100-g source values and selected
portions; a generated day outside 10% of the requested energy target is rejected.

## API at a glance

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness |
| `GET` | `/v1/products/barcode/{barcode}` | Open Food Facts lookup |
| `POST` | `/v1/labels/extract` | Multipart label image extraction |
| `POST` | `/v1/products/evaluate` | Deterministic additive, allergen, and nutrition-limit evaluation |
| `POST` | `/v1/family/advice` | Rule-constrained family explanation |
| `POST` | `/v1/compare` | Compare 2-4 normalized product payloads |
| `GET`, `POST` | `/v1/diary/{member_id}` | Read or add intake entries |
| `POST` | `/v1/meal-plans/weekly` | Generate a USDA/IFCT-based 7-day plan |
| `POST` | `/v1/meal-plans/export/{format}` | Export a plan as `csv` or `pdf` |

Example barcode lookup:

```sh
curl http://127.0.0.1:8000/v1/products/barcode/3017620422003
```

Example label upload:

```sh
curl -X POST http://127.0.0.1:8000/v1/labels/extract \
  -F 'image=@nutrition-label.jpg;type=image/jpeg'
```

## Project layout

```text
foodlens/       FastAPI routes, data models, rules, providers, and import tools
mobile/         Flutter application and mobile setup notes
tests/          Backend, API, importer, and export tests
docs/assets/    README artwork
```

## Tests

```sh
pip install -e '.[test]'
pytest
```

The test suite covers code normalization and matching, importers, deterministic safety
flags, provider-schema validation, USDA/IFCT calorie recalculation, API input handling,
and CSV/PDF exports.

## Current scope and limitations

- **Reference data is not included.** Import reviewed, properly licensed additive and
  IFCT data before relying on those checks or local meal plans.
- **Provider credentials are not included.** VLM, coach, and (when using USDA) FoodData
  Central credentials must be configured.
- **No TFLite layout model is bundled.** Label analysis currently sends an image to the
  configured server-side VLM; on-device cropping is not implemented.
- **No product-score algorithm is included.** A verified `overall_score` may be supplied
  to the family-advice endpoint; the coach only suggests a swap when it is below 60.
- **No authentication is implemented.** The diary and family APIs are suitable for
  local development only; do not expose this service publicly with personal data.
- **Not medical advice.** A missing rule match is not a safety clearance. Label coverage,
  allergen declarations, data provenance, and individual thresholds must be verified.
