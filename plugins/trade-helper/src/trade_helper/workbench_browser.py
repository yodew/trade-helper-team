"""A private file performs the one-time form handoff; no credentials enter URLs."""

from __future__ import annotations

import base64
import hashlib
import html
from pathlib import Path
from uuid import uuid4

from .private_files import write_private
from .workbench_client import prepare_browser
from .workbench_models import ServiceRecord
from .workbench_storage import WorkbenchPaths


def create_launch_document(paths: WorkbenchPaths, record: ServiceRecord) -> Path:
    grant = prepare_browser(record)
    script = 'document.getElementById("handoff").submit();'
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    action = record.origin + "/_session"
    document = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="referrer" content="no-referrer"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{digest}'; form-action {record.origin}; base-uri 'none'"><title>打开外贸助手</title><form id="handoff" action="{action}" method="post"><input type="hidden" name="nonce" value="{html.escape(grant.nonce.get_secret_value(), quote=True)}"><button type="submit">打开工作台</button></form><script>{script}</script></html>'''
    path = paths.root / ("open-" + uuid4().hex + ".html")
    write_private(path, document.encode())
    # Handoffs expire independently; retain a small set for slow browser launches.
    older = sorted(paths.root.glob("open-*.html"), key=lambda item: item.stat().st_mtime, reverse=True)[16:]
    for item in older:
        item.unlink(missing_ok=True)
    return path
