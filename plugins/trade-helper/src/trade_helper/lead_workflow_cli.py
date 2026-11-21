"""Stage an evidence batch from a local research file."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from .database import CustomerDatabase
from .lead_workflow import LeadWorkflow
from .lead_workflow_models import LeadError, ResearchBatchInput


class StageArguments(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)
    input: Path
    db: Path | None


def stage_leads(args: argparse.Namespace) -> None:
    try:
        selection = StageArguments.model_validate(args)
        limit = 1024 * 1024
        with selection.input.open("rb") as stream:
            content = stream.read(limit + 1)
        if len(content) > limit:
            raise LeadError("LEAD_INPUT_TOO_LARGE", "候选文件不能超过 1 MB。")
        batch = LeadWorkflow(CustomerDatabase(selection.db)).stage(ResearchBatchInput.model_validate_json(content))
    except (LeadError, OSError, ValidationError) as exc:
        code = exc.code if isinstance(exc, LeadError) else "LEAD_INPUT_INVALID"
        message = str(exc) if isinstance(exc, LeadError) else "无法暂存候选，请检查文件格式和数据目录。"
        print(json.dumps({"status": "failed", "code": code, "message": message}, ensure_ascii=False))
        raise SystemExit(1) from None
    print(json.dumps({
        "status": "staged",
        "batch_id": batch.id,
        "candidate_count": len(batch.candidates),
        "deduplicated_count": batch.deduplicated,
    }, ensure_ascii=False))


def register_lead_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    leads = commands.add_parser("leads", help="暂存已研究的潜客候选")
    actions = leads.add_subparsers(dest="lead_command", required=True)
    stage = actions.add_parser("stage", help="排序并暂存证据 JSON，输出结构化结果")
    _ = stage.add_argument("--input", required=True, type=Path)
    _ = stage.add_argument("--db", type=Path, help="指定与工作台相同的客户库")
    stage.set_defaults(handler=stage_leads)
