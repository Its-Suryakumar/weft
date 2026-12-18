"""Export JSON Schemas (draft 2020-12) generated from the Pydantic models."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agentweb import SPEC_VERSION
from agentweb.schemas.representation import DOCUMENT_MODELS

SCHEMA_BASE = "https://github.com/Its-Suryakumar/agentweb/blob/main/specification/schemas"


def schema_for(name: str) -> dict[str, Any]:
    model = DOCUMENT_MODELS[name]
    schema = model.model_json_schema(mode="serialization")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"{SCHEMA_BASE}/{name}.schema.json",
        "title": f"AgentWeb {name} (format {SPEC_VERSION})",
        **{k: v for k, v in schema.items() if k != "title"},
    }


def render(name: str) -> str:
    return json.dumps(schema_for(name), indent=2, sort_keys=True) + "\n"


def write_schemas(directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for name in DOCUMENT_MODELS:
        path = directory / f"{name}.schema.json"
        path.write_text(render(name), encoding="utf-8")
        paths.append(path)
    return paths
