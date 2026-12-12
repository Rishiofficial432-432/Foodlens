from foodlens.external_ai import _strict_schema
from foodlens.schemas import LabelExtraction


def test_provider_schema_requires_every_nested_property():
    schema = _strict_schema(LabelExtraction)
    assert set(schema["required"]) == set(schema["properties"])
    definitions = schema["$defs"]
    for definition in definitions.values():
        if "properties" in definition:
            assert set(definition["required"]) == set(definition["properties"])
            assert definition["additionalProperties"] is False
