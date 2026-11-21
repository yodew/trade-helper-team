"""Reject workbench packages whose entry page references missing or remote assets."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Final
from urllib.parse import urlsplit


STATIC_ROOT: Final = "plugins/trade-helper/src/trade_helper/workbench_static/"


class WorkbenchBuildError(ValueError):
    """A standalone workbench asset contract is incomplete."""


class EntryAssets(HTMLParser):
    """Accumulate entry references while parsing the generated HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.references: list[str] = []
        self.script_count: int = 0
        self.stylesheet_count: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "script" and attributes.get("src"):
            self.references.append(attributes["src"] or "")
            self.script_count += 1
        if tag == "link" and attributes.get("rel") == "stylesheet":
            self.references.append(attributes.get("href") or "")
            self.stylesheet_count += 1


def validate_workbench(entry: bytes, available: frozenset[str]) -> None:
    """Require local, shipped entry scripts and styles for offline end-user startup."""
    parser = EntryAssets()
    parser.feed(entry.decode("utf-8"))
    if not parser.script_count or not parser.stylesheet_count:
        raise WorkbenchBuildError("工作台入口缺少预构建脚本或样式，请先构建前端。")
    for reference in parser.references:
        url = urlsplit(reference)
        if url.scheme or url.netloc or url.query or url.fragment or not url.path.startswith("/assets/") or any(part in {".", ".."} for part in url.path.split("/")):
            raise WorkbenchBuildError("工作台入口包含不支持的资源地址，请重新构建前端。")
        if STATIC_ROOT + url.path.lstrip("/") not in available:
            raise WorkbenchBuildError("工作台预构建资源缺失，请重新构建前端。")
