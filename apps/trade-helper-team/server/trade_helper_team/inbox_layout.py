"""Build inert, bounded email markup from a small set of presentation elements."""

import re
from html import escape
from html.parser import HTMLParser

from .mail_styles import attributes, stylesheet

LAYOUT_VERSION = "<!--trade-mail-v2-->"

ALLOWED = frozenset(
    [
        "img",
        "font",
        "body",
        "address",
        "b",
        "blockquote",
        "br",
        "center",
        "code",
        "dd",
        "del",
        "div",
        "dl",
        "dt",
        "em",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "i",
        "ins",
        "li",
        "ol",
        "p",
        "pre",
        "s",
        "small",
        "span",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    ]
)
HIDDEN = frozenset(
    [
        "head",
        "script",
        "style",
        "title",
        "form",
        "iframe",
        "noscript",
        "object",
        "svg",
        "math",
        "template",
        "video",
        "audio",
    ]
)
VOID = frozenset(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    ]
)
BLOCK = frozenset(
    [
        "address",
        "blockquote",
        "center",
        "dd",
        "div",
        "dl",
        "dt",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "ol",
        "p",
        "pre",
        "table",
        "tr",
        "ul",
    ]
)
MAX_SOURCE = 512 * 1024
MAX_NODES = 10000


class MailLayout(HTMLParser):
    """Rebuild display markup using the safe mail presentation subset."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.markup: list[str] = []
        self.text: list[str] = []
        self.hidden: list[str] = []
        self.styles: list[str] = []
        self.nodes = 0
        self.pre = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ValueError("Too many email elements")
        values = dict(attrs)
        style = (values.get("style") or "").replace(" ", "").lower()
        if (
            self.hidden
            or tag in HIDDEN
            or "hidden" in values
            or "display:none" in style
            or "visibility:hidden" in style
        ):
            if tag not in VOID:
                self.hidden.append(tag)
            return
        if tag == "img":
            if options := attributes(tag, values):
                self.markup.append(f"<img{options}>")
            if alt := values.get("alt"):
                self.text.append(f"[{alt[:160]}]")
            return
        if tag not in ALLOWED:
            return
        if tag == "pre":
            self.pre = True
        if tag in BLOCK or tag in {"br", "hr"}:
            self.text.append("\n")
        if tag == "li":
            self.text.append("• ")
        if tag in {"th", "td"}:
            self.text.append("\t")
        self.markup.append(f"<{tag}{attributes(tag, values)}>")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag == "pre":
            self.pre = False
        if tag in ALLOWED and tag not in VOID:
            self.markup.append(f"</{tag}>")
        if tag in BLOCK:
            self.text.append("\n")

    def handle_data(self, data: str) -> None:
        if self.hidden in (["style"], ["head", "style"]):
            if rules := stylesheet(data):
                self.styles.append(rules)
        elif not self.hidden:
            if not self.pre:
                data = re.sub(r"\s+", " ", data)
            self.markup.append(escape(data))
            self.text.append(data)


def layout(content: str) -> tuple[str, str]:
    """Return text for replies and optional display markup. Never serve raw HTML."""
    parser = MailLayout()
    try:
        parser.feed(content[:MAX_SOURCE].replace("\x00", ""))
        parser.close()
    except (ValueError, AssertionError, RecursionError):
        return "".join(parser.text).strip(), ""
    plain = re.sub(r" *\n[ \t]*", "\n", "".join(parser.text)).strip()
    plain = re.sub(r"\n{3,}", "\n\n", plain)
    markup = "".join(parser.markup).strip()
    if parser.styles:
        markup = "<style>" + "".join(parser.styles) + "</style>" + markup
    if not plain and "<img " not in markup and "data-mail-bg=" not in markup:
        markup = ""
    if len(content) > MAX_SOURCE or len(markup) > MAX_SOURCE:
        markup = ""
    if markup:
        markup = LAYOUT_VERSION + markup
    return plain, markup
