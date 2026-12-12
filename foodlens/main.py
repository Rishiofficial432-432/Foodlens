from contextlib import asynccontextmanager
import csv
from html import escape
from io import BytesIO, StringIO

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response
from requests import RequestException
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from foodlens import models
from foodlens.additives import evaluate_product
from foodlens.database import Base, engine, get_session
from foodlens.external_ai import extract_label, generate_family_advice
from foodlens.meal_planner import (
    MealPlanExportRequest,
    WeeklyPlanRequest,
    create_weekly_plan,
)
from foodlens.openfoodfacts import get_product
from foodlens.schemas import (
    DiaryEntryInput,
    FamilyAdvice,
    ProductEvaluationRequest,
)
from foodlens.config import settings


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="FoodLens API", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/products/barcode/{barcode}")
async def barcode_lookup(barcode: str, session: Session = Depends(get_session)):
    try:
        product = await run_in_threadpool(get_product, session, barcode)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except RequestException as error:
        raise HTTPException(status_code=502, detail="Open Food Facts lookup failed") from error
    if product is None:
        raise HTTPException(status_code=404, detail="Product was not found")
    return product


@app.post("/v1/labels/extract")
async def label_extract(image: UploadFile = File(...)):
    allowed_types = {"image/jpeg", "image/png", "image/webp"}
    if image.content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="Upload a JPEG, PNG, or WebP label image")
    content = await image.read(settings.max_image_bytes + 1)
    if len(content) > settings.max_image_bytes:
        raise HTTPException(status_code=413, detail="Image exceeds the configured size limit")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded image is empty")
    is_jpeg = content.startswith(b"\xff\xd8\xff")
    is_png = content.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    matches_type = (
        (image.content_type == "image/jpeg" and is_jpeg)
        or (image.content_type == "image/png" and is_png)
        or (image.content_type == "image/webp" and is_webp)
    )
    if not matches_type:
        raise HTTPException(status_code=415, detail="Image content does not match a supported format")
    return await extract_label(content, image.content_type)


@app.post("/v1/products/evaluate")
def product_evaluate(
    body: ProductEvaluationRequest,
    session: Session = Depends(get_session),
):
    return evaluate_product(session, body.product, body.family_profiles)


@app.post("/v1/family/advice", response_model=FamilyAdvice)
async def family_advice(body: ProductEvaluationRequest, session: Session = Depends(get_session)):
    deterministic = evaluate_product(session, body.product, body.family_profiles)
    result = await generate_family_advice({
        "product": body.product.model_dump(mode="json"),
        "family_profiles": [profile.model_dump(mode="json") for profile in body.family_profiles],
        "deterministic_rules": deterministic,
        "overall_score": body.overall_score,
    })
    member_results = {member["member_id"]: member for member in deterministic["family_results"]}
    generated_verdicts = {}
    for verdict in result.family_member_verdicts:
        if verdict.member_id in member_results:
            generated_verdicts.setdefault(verdict.member_id, verdict)
    verdicts = []
    for profile in body.family_profiles:
        rule_result = member_results[profile.id]
        verdict = generated_verdicts.get(profile.id)
        if verdict is not None:
            status = verdict.status
            if rule_result["status"] == "avoid":
                status = "Avoid"
            elif rule_result["status"] in {"moderate_limit", "insufficient_data"}:
                status = "Moderate / Limit"
            verdicts.append(verdict.model_copy(update={"status": status}))
        else:
            status = "Moderate / Limit" if rule_result["status"] != "avoid" else "Avoid"
            verdicts.append({
                "member_id": profile.id,
                "status": status,
                "reason": "The coach did not return a verdict; deterministic flags take precedence.",
            })
    actionable_swap = result.actionable_swap
    if body.overall_score is None or body.overall_score >= 60:
        actionable_swap = None
    return result.model_copy(update={
        "family_member_verdicts": verdicts,
        "actionable_swap": actionable_swap,
    })


@app.post("/v1/meal-plans/weekly")
async def weekly_meal_plan(body: WeeklyPlanRequest, session: Session = Depends(get_session)):
    return await create_weekly_plan(body, session)


@app.post("/v1/meal-plans/export/{format}")
def export_meal_plan(format: str, body: MealPlanExportRequest):
    if format == "csv":
        def csv_text(value: str) -> str:
            if value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
                return f"'{value}"
            return value

        stream = StringIO()
        writer = csv.writer(stream)
        writer.writerow(["day", "meal", "food", "food_id", "source", "portion_g", "energy_kcal"])
        for day in sorted(body.days, key=lambda item: item.day):
            for meal in day.meals:
                for food in meal.foods:
                    writer.writerow([
                        day.day,
                        csv_text(meal.name),
                        csv_text(food.description),
                        food.food_id,
                        food.source,
                        food.portion_g,
                        food.energy_kcal,
                    ])
        writer.writerow([])
        writer.writerow(["daily_calorie_target_kcal", body.daily_calorie_target])
        content = stream.getvalue().encode("utf-8")
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="foodlens-meal-plan.csv"'},
        )
    if format == "pdf":
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib import colors
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        output = BytesIO()
        document = SimpleDocTemplate(output, pagesize=letter)
        styles = getSampleStyleSheet()
        content = [
            Paragraph("FoodLens 7-Day Meal Plan", styles["Title"]),
            Paragraph(f"Daily calorie target: {body.daily_calorie_target} kcal", styles["Normal"]),
            Spacer(1, 12),
        ]
        for day in sorted(body.days, key=lambda item: item.day):
            content.append(Paragraph(
                f"Day {day.day} - {day.verified_energy_kcal:.0f} kcal",
                styles["Heading2"],
            ))
            rows = [["Meal", "Food", "Source", "Portion (g)", "Energy (kcal)"]]
            for meal in day.meals:
                for food in meal.foods:
                    rows.append([
                        Paragraph(escape(meal.name), styles["BodyText"]),
                        Paragraph(escape(food.description), styles["BodyText"]),
                        food.source,
                        f"{food.portion_g:g}",
                        f"{food.energy_kcal:.1f}",
                    ])
            table = Table(rows, repeatRows=1, colWidths=[70, 180, 55, 75, 75])
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2E6B4E")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            content.extend([table, Spacer(1, 8)])
        content.append(Paragraph(
            "Nutrition values use USDA FoodData Central or imported IFCT data and are not medical advice.",
            styles["Italic"],
        ))
        document.build(content)
        return Response(
            content=output.getvalue(),
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="foodlens-meal-plan.pdf"'},
        )
    raise HTTPException(status_code=422, detail="Export format must be csv or pdf")


@app.get("/v1/diary/{member_id}")
def list_diary(member_id: str, session: Session = Depends(get_session)):
    entries = session.scalars(
        select(models.DiaryEntry)
        .where(models.DiaryEntry.member_id == member_id)
        .order_by(models.DiaryEntry.logged_at.desc())
        .limit(250)
    ).all()
    return [
        {
            "id": item.id,
            "member_id": item.member_id,
            "product_name": item.product_name,
            "quantity_g": item.quantity_g,
            "energy_kcal": item.energy_kcal,
            "protein_g": item.protein_g,
            "carbohydrates_g": item.carbohydrates_g,
            "total_fat_g": item.total_fat_g,
            "logged_at": item.logged_at,
        }
        for item in entries
    ]


@app.post("/v1/diary/{member_id}", status_code=201)
def add_diary_entry(
    member_id: str,
    body: DiaryEntryInput,
    session: Session = Depends(get_session),
):
    entry = models.DiaryEntry(member_id=member_id, **body.model_dump())
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return {
        "id": entry.id,
        "member_id": entry.member_id,
        "product_name": entry.product_name,
        "quantity_g": entry.quantity_g,
        "energy_kcal": entry.energy_kcal,
        "protein_g": entry.protein_g,
        "carbohydrates_g": entry.carbohydrates_g,
        "total_fat_g": entry.total_fat_g,
        "logged_at": entry.logged_at,
    }


@app.post("/v1/compare")
def compare_products(products: list[dict]):
    if not 2 <= len(products) <= 4:
        raise HTTPException(status_code=422, detail="Compare between two and four products")
    fields = ("energy_kcal", "protein_g", "carbohydrates_g", "total_sugars_g",
              "total_fat_g", "saturated_fat_g", "sodium_mg")
    return {
        "products": [
            {
                "product_name": item.get("product_name"),
                "nutrition_facts": item.get("nutrition_facts", {}),
            }
            for item in products
        ],
        "comparison_fields": list(fields),
        "data_note": "Compare values only when their nutrition bases are the same.",
    }
