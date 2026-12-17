"""A deliberately small, URL-free CSS grammar for HTML mail in the isolated reader."""

import re
from html import escape
from urllib.parse import urlsplit

# Accept only complete literal values. No escapes, variables, imports, selectors
# with attribute tests, or functions other than numeric color functions.
PROPERTY = re.compile(
    r"(?:color|background(?:-color|-position|-repeat|-size)?|vertical-align|text-(?:align|decoration|indent|transform)"
    r"|font(?:-size|-family|-weight|-style)?|line-height|letter-spacing|word-(?:break|spacing|wrap)|white-space"
    r"|(?:max-)?(?:width|height)|padding(?:-left|-right|-bottom|-top)?|margin(?:-left|-right|-bottom|-top)?"
    r"|border(?:-left|-right|-top|-bottom)?(?:-width|-color|-style|-radius|-spacing|-collapse)?|table-layout)"
)
LITERAL = re.compile(r"""[\w\s#%,.'"/-]{1,240}""")
COLOR = re.compile(r"(?:rgba?|hsla?)\([0-9.,% /+-]{3,56}\)", re.I)
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,79}")
DIMENSION = re.compile(r"(?:[0-9]{1,4}(?:\.\d{1,3})?)(?:%|px|pt)?", re.I)
EMBEDDED = re.compile(r"data:image/(?:png|jpeg|gif|webp);base64,[a-z0-9+/]+=*", re.I)


def declarations(source: str) -> str:
    allowed = []
    for entry in source[:8192].split(";")[:100]:
        name, _, value = entry.partition(":")
        name = name.strip().lower()
        if name == "valign":
            name = "vertical-align"
        if not PROPERTY.fullmatch(name):
            continue
        value = value.strip().removesuffix("!important").strip()
        if not (LITERAL.fullmatch(value) or COLOR.fullmatch(value)):
            continue
        if "/*" in value or "*/" in value or any(ch in value for ch in "\r\n"):
            continue
        if name in {"width", "height", "max-height", "max-width"}:
            if value != "auto" and not DIMENSION.fullmatch(value):
                continue
        if name == "white-space" and value not in {"normal", "pre-wrap", "pre-line"}:
            continue
        if name == "background":
            if not re.fullmatch(r"#[0-9a-fA-F]{3,8}|[a-zA-Z]+",value) and not COLOR.fullmatch(value):
                continue
            name = "background-color"
        allowed.append(f"{name}:{value}")
    return ";".join(allowed)


def stylesheet(source: str) -> str:
    output = []
    for rule in source[:65536].split("}")[:300]:
        selector, _, raw = rule.partition("{")
        selector = selector.strip()
        if not re.fullmatch(r"[A-Za-z0-9_.*#, >\t\n-]{1,160}", selector):
            continue
        if css := declarations(raw):
            output.append(f"{selector}{{{css}}}")
    return "".join(output)


def image_url(value: str) -> str:
    """Keep HTTPS image references inert until a reader opts in. Never fetch on the server."""
    if len(value) > 3072 or re.search(r"""[\s\x00-\x1f\x7f<>"'\\]""",value):
        return ""
    if value.startswith("//"):
        value = "https:" + value
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if (parts.scheme not in {"https","http"} or parts.username is not None or
                parts.port not in (None,443) or host.endswith((".local",".localhost",".internal",".lan",".home",".arpa")) or
                not re.fullmatch(r"(?:[a-z0-9-]{1,63}\.)+[a-z]{2,63}",host)):
            return ""
    except ValueError:
        return ""
    return parts._replace(scheme="https",fragment="").geturl()


def attributes(tag: str, attrs: dict[str,str | None]) -> str:
    clean: dict[str,str] = {}
    if css := declarations(attrs.get("style") or ""):
        clean["style"] = css
    for key in ("class","id"):
        names = [token for token in (attrs.get(key) or "").split()[:12] if NAME.fullmatch(token)]
        if names:
            clean[key] = " ".join(names)
    for key in ("width","height"):
        if DIMENSION.fullmatch(value := attrs.get(key) or ""):
            clean[key] = value
    if tag == "table":
        for key in ("cellspacing","cellpadding","border"):
            if re.fullmatch(r"[0-9]{1,2}",value := attrs.get(key) or ""):
                clean[key] = value
        if attrs.get("role") == "presentation":
            clean["role"] = "presentation"
    if tag in {"th","td"}:
        for key in ("colspan","rowspan"):
            if re.fullmatch(r"[1-9][0-9]?",value := attrs.get(key) or ""):
                clean[key] = value
    if (valign := attrs.get("valign")) in ("top","middle","bottom","baseline"):
        clean["valign"] = valign
    if (align := attrs.get("align")) in ("left","center","right","justify"):
        clean["align"] = align
    key = "color" if tag == "font" else "bgcolor"
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}|[A-Za-z]{1,24}",value := attrs.get(key) or ""):
        clean[key] = value
    if tag == "font":
        if LITERAL.fullmatch(face := attrs.get("face") or ""):
            clean["face"] = face
        if re.fullmatch(r"[1-7]",size := attrs.get("size") or ""):
            clean["size"] = size
    if tag == "img":
        src = (attrs.get("src") or "").strip()
        if len(src) < 262144 and EMBEDDED.fullmatch(src):
            clean["src"] = src
        elif url := image_url(src):
            clean["data-mail-src"] = url
        else:
            return ""
        clean["alt"] = (attrs.get("alt") or "")[:160]
        clean["referrerpolicy"] = "no-referrer"
    elif tag in {"body","table","tr","td","th"}:
        if bg := image_url(attrs.get("background") or ""):
            clean["data-mail-bg"] = bg
    return "".join(f' {key}="{escape(value)}"' for key,value in clean.items())
