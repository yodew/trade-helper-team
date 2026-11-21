"""Read schema support declarations from captured source without importing it."""

from __future__ import annotations

import ast
from typing import TypedDict

from release_payload import PayloadFile, ReleaseInputError


class SchemaDeclaration(TypedDict):
    status: str
    read_versions: list[int]
    write_versions: list[int]
    requires_structural_match: bool


def schema_declaration(payload: tuple[PayloadFile, ...]) -> SchemaDeclaration:
    source = next((item for item in payload if item.path.endswith("/trade_helper/database_schema.py")), None)
    if source is None:
        return {"status": "pending", "read_versions": [], "write_versions": [], "requires_structural_match": True}
    values: dict[str, list[int]] = {}
    for statement in ast.parse(source.content).body:
        target = None
        value = None
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            target, value = statement.target.id, statement.value
        elif isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
            target, value = statement.targets[0].id, statement.value
        if target in {"SUPPORTED_READ_VERSIONS", "SUPPORTED_WRITE_VERSIONS"} and value is not None:
            versions = ast.literal_eval(value)
            if not isinstance(versions, tuple) or not versions or any(not isinstance(item, int) or isinstance(item, bool) or item < 0 for item in versions):
                raise ReleaseInputError("数据库 schema 支持声明无效。")
            values[target] = sorted(set(versions))
    if set(values) != {"SUPPORTED_READ_VERSIONS", "SUPPORTED_WRITE_VERSIONS"}:
        raise ReleaseInputError("数据库 schema 支持声明缺失。")
    return {
        "status": "declared", "read_versions": values["SUPPORTED_READ_VERSIONS"],
        "write_versions": values["SUPPORTED_WRITE_VERSIONS"], "requires_structural_match": True,
    }
