from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from foodlens.database import Base


class Additive(Base):
    __tablename__ = "additives"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    synonyms_json: Mapped[str] = mapped_column(Text, default="[]")
    functional_class: Mapped[str | None] = mapped_column(String(255), nullable=True)
    risk_level: Mapped[str] = mapped_column(String(16), default="unknown")
    vegetarian: Mapped[bool | None] = mapped_column(nullable=True)
    vegan: Mapped[bool | None] = mapped_column(nullable=True)
    halal: Mapped[bool | None] = mapped_column(nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ProductCache(Base):
    __tablename__ = "product_cache"

    barcode: Mapped[str] = mapped_column(String(32), primary_key=True)
    payload_json: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class NutritionFood(Base):
    __tablename__ = "nutrition_foods"

    food_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    energy_kcal_per_100g: Mapped[float] = mapped_column(Float)
    protein_g_per_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
    carbohydrates_g_per_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
    fat_g_per_100g: Mapped[float | None] = mapped_column(Float, nullable=True)
    allergens_json: Mapped[str] = mapped_column(Text, default="[]")
    source: Mapped[str] = mapped_column(String(32), default="IFCT")
    source_version: Mapped[str | None] = mapped_column(String(128), nullable=True)


class DiaryEntry(Base):
    __tablename__ = "diary_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    member_id: Mapped[str] = mapped_column(String(128), index=True)
    product_name: Mapped[str] = mapped_column(String(255))
    quantity_g: Mapped[float] = mapped_column(Float)
    energy_kcal: Mapped[float | None] = mapped_column(Float, nullable=True)
    protein_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    carbohydrates_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_fat_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    logged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )
