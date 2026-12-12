import base64
import json
from typing import Any

import httpx
from fastapi import HTTPException

from foodlens.config import settings
from foodlens.prompts import FAMILY_COACH_PROMPT, LABEL_EXTRACTION_PROMPT
from foodlens.schemas import FamilyAdvice, LabelExtraction


def _strict_schema(model: Any) -> dict[str, Any]:
    schema = model.model_json_schema()

    def normalize(node: Any) -> None:
        if not isinstance(node, dict):
            return
        properties = node.get("properties")
        if isinstance(properties, dict):
            node["required"] = list(properties)
            node["additionalProperties"] = False
            for child in properties.values():
                normalize(child)
        for key in ("items", "anyOf", "allOf", "oneOf"):
            child = node.get(key)
            if isinstance(child, list):
                for item in child:
                    normalize(item)
            else:
                normalize(child)
        definitions = node.get("$defs")
        if isinstance(definitions, dict):
            for definition in definitions.values():
                normalize(definition)

    normalize(schema)
    return schema


def _chat_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/chat/completions"


async def extract_label(image: bytes, mime_type: str) -> LabelExtraction:
    if not settings.vlm_base_url or not settings.vlm_model:
        raise HTTPException(status_code=503, detail="Label extraction provider is not configured")
    schema = _strict_schema(LabelExtraction)
    headers = {"Authorization": f"Bearer {settings.vlm_api_key}"} if settings.vlm_api_key else {}
    payload = {
        "model": settings.vlm_model,
        "temperature": 0,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": LABEL_EXTRACTION_PROMPT},
                {"type": "image_url", "image_url": {
                    "url": f"data:{mime_type};base64,{base64.b64encode(image).decode('ascii')}"
                }},
            ],
        }],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "food_label", "strict": True, "schema": schema},
        },
    }
    return await _post_structured(_chat_url(settings.vlm_base_url), headers, payload, LabelExtraction)


async def generate_family_advice(payload: dict[str, Any]) -> FamilyAdvice:
    if not settings.coach_base_url or not settings.coach_model:
        raise HTTPException(status_code=503, detail="Nutrition coach provider is not configured")
    schema = _strict_schema(FamilyAdvice)
    headers = {"Authorization": f"Bearer {settings.coach_api_key}"} if settings.coach_api_key else {}
    request = {
        "model": settings.coach_model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": FAMILY_COACH_PROMPT},
            {"role": "user", "content": json.dumps(payload)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "family_advice", "strict": True, "schema": schema},
        },
    }
    return await _post_structured(
        _chat_url(settings.coach_base_url), headers, request, FamilyAdvice
    )


async def _post_structured(url: str, headers: dict[str, str], payload: dict[str, Any], model: Any) -> Any:
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="AI provider request failed") from error
    try:
        content = response.json()["choices"][0]["message"]["content"]
        return model.model_validate_json(content)
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise HTTPException(status_code=502, detail="AI provider returned invalid structured output") from error
