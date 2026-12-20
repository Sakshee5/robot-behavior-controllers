"""JSON Schema checks shared by the controller and provider boundary."""

import json
from copy import deepcopy
from functools import lru_cache

from jsonschema import Draft202012Validator


@lru_cache(maxsize=256)
def _check_schema(serialized):
    # Repeated gestures and profiles share schemas. Key on content so edits are revalidated.
    Draft202012Validator.check_schema(json.loads(serialized))


def check_schema(schema):
    _check_schema(json.dumps(schema, allow_nan=False))


def validate_payload(schema, data, *, defaults=False):
    if not isinstance(data, dict):
        raise TypeError("Expected JSON object")
    try:
        json.dumps(data, allow_nan=False)
    except TypeError as exc:
        raise ValueError("Expected JSON-compatible field values") from exc
    if defaults:
        data = deepcopy(data)
        for key, prop in schema.get("properties", {}).items():
            if isinstance(prop, dict) and "default" in prop:
                data.setdefault(key, deepcopy(prop["default"]))
    error = next(Draft202012Validator(schema).iter_errors(data), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    return data
