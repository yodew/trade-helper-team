"""Shared email-plan errors and stable JSON hashing."""

from __future__ import annotations

import hashlib
import json

from pydantic import JsonValue


class EmailPlanError(ValueError):
    code = "EMAIL_PLAN_INVALID"


def canonical_json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
