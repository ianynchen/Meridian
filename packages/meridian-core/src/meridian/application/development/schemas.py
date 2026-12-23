"""The parts of an output schema: each object has all its fields and no other one."""

TEXT: dict[str, object] = {"type": "string"}


def object_of(**properties: object) -> dict[str, object]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def list_of(item: dict[str, object]) -> dict[str, object]:
    return {"type": "array", "items": item}
