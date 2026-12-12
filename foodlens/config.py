from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./foodlens.db"
    openfoodfacts_user_agent: str = "FoodLens/0.1 (contact: configure-me)"
    vlm_base_url: str | None = None
    vlm_api_key: str | None = None
    vlm_model: str | None = None
    coach_base_url: str | None = None
    coach_api_key: str | None = None
    coach_model: str | None = None
    usda_api_key: str | None = None
    max_image_bytes: int = 12 * 1024 * 1024

    model_config = SettingsConfigDict(env_file=".env", env_prefix="FOODLENS_")


settings = Settings()
