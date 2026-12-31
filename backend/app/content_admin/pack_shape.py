"""Validate the fixed, internal schema vocabulary used by the handoff."""

import re
from collections.abc import Iterator
from typing import Any
from uuid import UUID

from app.content_admin.common import Obj
from app.content_admin.intake_shapes import SCHEMAS
from app.content_admin.wire import canonical


def errors(name: str, value: Any) -> Iterator[str]:
    if name in SCHEMAS:
        root = SCHEMAS[name]
        rule = root["$defs"]["situation"] if name == "situation" else root
    else:
        root = SCHEMAS["api"]
        rule = root["schemas"][name]
    yield from walk(root, rule, value, "")


def walk(root: Obj, rule: Obj, value: Any, path: str) -> Iterator[str]:
    if "$ref" in rule:
        ref = rule["$ref"]
        key = ref.rsplit("/", 1)[1]
        rule = root["$defs" if ref.startswith("#/$defs/") else "schemas"][key]
    kind = {
        str: "string",
        type(None): "null",
        int: "integer",
        float: "number",
        bool: "boolean",
        list: "array",
        dict: "object",
    }[type(value)]
    types = rule.get("type", kind)
    allowed = [types] if isinstance(types, str) else types
    if kind not in allowed and not (kind == "integer" and "number" in allowed):
        yield path
        return
    if "const" in rule and value != rule["const"]:
        yield path
    if "enum" in rule and not any(type(x) is type(value) and x == value for x in rule["enum"]):
        yield path
    if isinstance(value, dict):
        props = rule.get("properties", {})
        for k in rule.get("required", []):
            if k not in value:
                yield path + "/" + k
        if rule.get("additionalProperties") is False and value.keys() - props.keys():
            yield path
        for k in props.keys() & value.keys():
            yield from walk(root, props[k], value[k], path + "/" + k)
    elif isinstance(value, list):
        if len(value) < rule.get("minItems", 0):
            yield path
        if rule.get("uniqueItems") and len(set(map(canonical, value))) != len(value):
            yield path
        if "items" in rule:
            for i, x in enumerate(value):
                yield from walk(root, rule["items"], x, f"{path}/{i}")
    elif isinstance(value, str):
        if len(value.strip()) < rule.get("minLength", 0) or len(value) > rule.get(
            "maxLength", 33554432
        ):
            yield path
        if "pattern" in rule and not re.search(rule["pattern"], value):
            yield path
        if rule.get("format") == "uuid":
            try:
                if str(UUID(value)) != value.lower():
                    yield path
            except ValueError:
                yield path
    elif type(value) in (int, float):
        if value < rule.get("minimum", value) or value > rule.get("maximum", value):
            yield path
