from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime
from typing import Any
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations


ALLOWED_SOURCE_TYPES = {
    "customs_shipment", "procurement", "buyer_request", "official_website",
    "corporate_registry", "sec_filing", "trade_show", "industry_directory",
    "marketplace", "product_page", "news", "other",
}
DIRECT_DEMAND_TYPES = {"customs_shipment", "procurement", "buyer_request"}
IDENTITY_TYPES = {"official_website", "corporate_registry", "sec_filing"}
RELEVANCE_VALUES = {"exact", "strong", "broad", "weak", "unrelated"}
ACCEPTED_CONTACT_VERIFICATION = {"verified_official_domain", "verified_public_source"}
REJECTED_CONTACT_VERIFICATION = {"unverified", "pattern_inferred", "guessed"}
EMAIL_STATUS_VALUES = {"verified", "not_found", "conflict", "not_attempted"}
ROLE_SCORES = {
    "importer": 10, "distributor": 9, "wholesaler": 8, "retailer": 7,
    "brand": 7, "procurement": 5, "manufacturer": 2,
}
RISK_PENALTIES = {
    "identity_conflict": 20,
    "country_conflict": 12,
    "website_unverified": 5,
    "contact_unverified": 5,
    "stale_only": 8,
    "supplier_only": 20,
    "personal_contact_only": 6,
    "inaccessible_evidence": 4,
}


def _domain(value: str) -> str:
    candidate = value.strip()
    if not candidate:
        return ""
    if "@" in candidate and "://" not in candidate:
        candidate = candidate.rsplit("@", 1)[-1]
    if "://" not in candidate:
        candidate = "https://" + candidate
    host = (urlparse(candidate).hostname or "").lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def _valid_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname)


def _same_domain(first: str, second: str) -> bool:
    return bool(first and second and (first == second or first.endswith("." + second) or second.endswith("." + first)))


def _is_search_result_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").casefold()
    path = parsed.path.casefold()
    return (
        ("google." in host and path in {"/search", "/url"})
        or (host.endswith("bing.com") and path.startswith("/search"))
        or (host.endswith("search.yahoo.com") and path.startswith("/search"))
    )


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.strptime(value.strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _as_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        result = default
    return max(minimum, min(maximum, result))


def _dedupe_key(candidate: dict[str, Any]) -> str:
    website = str(candidate.get("website") or "")
    website_domain = _domain(website) if _valid_url(website) else ""
    if website_domain:
        return "domain:" + website_domain
    company = "".join(c for c in str(candidate.get("company") or "").casefold() if c.isalnum())
    country = "".join(c for c in str(candidate.get("country") or "").casefold() if c.isalnum())
    return f"company:{company}:{country}"


def _item_key(item: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(item.get("type") or item.get("source_type") or ""),
        str(item.get("value") or item.get("url") or "").casefold(),
        str(item.get("event_date") or ""),
    )


def _merge_contact_research(first: Any, second: Any) -> dict[str, Any]:
    values = [value for value in (first, second) if isinstance(value, dict)]
    attempted = any(bool(value.get("attempted")) for value in values)
    statuses = {
        status
        for value in values
        if (status := str(value.get("email_status") or "").strip().casefold()) in EMAIL_STATUS_VALUES
    }
    if "verified" in statuses:
        email_status = "verified"
    elif "conflict" in statuses:
        email_status = "conflict"
    elif attempted or "not_found" in statuses:
        email_status = "not_found"
    else:
        email_status = "not_attempted"
    searched_dates = sorted(
        str(value.get("searched_at") or "").strip()[:10]
        for value in values
        if _parse_date(value.get("searched_at"))
    )
    channels = list(dict.fromkeys(
        str(item).strip()
        for value in values
        for item in value.get("channels_checked") or []
        if str(item).strip()
    ))
    pages = list(dict.fromkeys(
        str(item).strip()
        for value in values
        for item in value.get("pages_checked") or []
        if _valid_url(item) and not _is_search_result_url(str(item))
    ))
    notes = list(dict.fromkeys(
        str(value.get("notes") or "").strip()
        for value in values
        if str(value.get("notes") or "").strip()
    ))
    return {
        "attempted": attempted,
        "searched_at": searched_dates[-1] if searched_dates else "",
        "email_status": email_status,
        "channels_checked": channels,
        "pages_checked": pages,
        "notes": "；".join(notes),
    }


def _merge_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(candidates, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"Candidate {index} must be an object.")
        company = str(raw.get("company") or "").strip()
        if not company:
            raise ValueError(f"Candidate {index} is missing company.")
        candidate = {
            **raw,
            "company": company,
            "country": str(raw.get("country") or "").strip(),
            "website": str(raw.get("website") or "").strip(),
            "business_roles": list(raw.get("business_roles") or []),
            "contacts": list(raw.get("contacts") or []),
            "contact_research": _merge_contact_research(raw.get("contact_research"), None),
            "evidence": list(raw.get("evidence") or []),
            "risk_flags": list(raw.get("risk_flags") or []),
        }
        key = _dedupe_key(candidate)
        if key not in merged:
            merged[key] = candidate
            continue
        current = merged[key]
        for scalar in ("country", "website"):
            if not current.get(scalar) and candidate.get(scalar):
                current[scalar] = candidate[scalar]
        for field in ("business_roles", "risk_flags"):
            current[field] = list(dict.fromkeys([*current[field], *candidate[field]]))
        for field in ("contacts", "evidence"):
            items = [item for item in [*current[field], *candidate[field]] if isinstance(item, dict)]
            current[field] = list({_item_key(item): item for item in items}.values())
        current["contact_research"] = _merge_contact_research(
            current.get("contact_research"), candidate.get("contact_research")
        )
    return list(merged.values())


def _valid_evidence(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in candidate.get("evidence") or []:
        if not isinstance(item, dict) or not _valid_url(item.get("url")):
            continue
        url = str(item["url"]).strip()
        if _is_search_result_url(url):
            continue
        source_type = str(item.get("source_type") or "other")
        relevance = str(item.get("product_relevance") or "unrelated")
        result.append({
            **item,
            "source_type": source_type if source_type in ALLOWED_SOURCE_TYPES else "other",
            "product_relevance": relevance if relevance in RELEVANCE_VALUES else "unrelated",
            "url": url,
            "title": str(item.get("title") or source_type.replace("_", " ")).strip(),
            "summary": str(item.get("summary") or "").strip(),
        })
    return result


def _score_candidate(candidate: dict[str, Any], as_of: date, timeframe_months: int) -> dict[str, Any]:
    evidence = _valid_evidence(candidate)
    contacts = [item for item in candidate.get("contacts") or [] if isinstance(item, dict)]
    website = str(candidate.get("website") or "")
    website_domain = _domain(website) if _valid_url(website) else ""
    evidence = [
        {**item, "source_type": "other"}
        if item["source_type"] == "official_website" and not _same_domain(_domain(str(item["url"])), website_domain)
        else item
        for item in evidence
    ]
    source_types = {str(item["source_type"]) for item in evidence}
    source_domains = {_domain(str(item["url"])) for item in evidence} - {""}
    official_email = False
    public_email = False
    verified_emails: list[str] = []
    phone = False
    contact_page = False
    accepted_contacts: list[dict[str, Any]] = []
    for contact in contacts:
        if not contact.get("public_business_contact") or not _valid_url(contact.get("source_url")):
            continue
        if _is_search_result_url(str(contact.get("source_url"))):
            continue
        contact_type = str(contact.get("type") or "")
        value = str(contact.get("value") or "").strip()
        source_domain = _domain(str(contact.get("source_url") or ""))
        if contact_type == "email" and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            verification_status = str(contact.get("verification_status") or "").strip().casefold()
            if verification_status in REJECTED_CONTACT_VERIFICATION or contact.get("pattern_inferred") or contact.get("guessed"):
                continue
            official_domain_match = bool(
                _same_domain(_domain(value), website_domain)
                and _same_domain(source_domain, website_domain)
            )
            if verification_status and verification_status not in ACCEPTED_CONTACT_VERIFICATION:
                continue
            if verification_status == "verified_official_domain" and not official_domain_match:
                verification_status = "verified_public_source"
            elif not verification_status:
                verification_status = "verified_official_domain" if official_domain_match else "verified_public_source"
            public_email = True
            official_email = official_email or official_domain_match
            verified_emails.append(value)
            accepted_contacts.append({**contact, "verification_status": verification_status})
        elif contact_type in {"phone", "whatsapp"} and len(re.sub(r"\D", "", value)) >= 7:
            phone = True
            accepted_contacts.append(contact)
        elif contact_type == "contact_page" and _valid_url(value):
            contact_page = contact_page or bool(_same_domain(_domain(value), website_domain) and _same_domain(source_domain, website_domain))
            accepted_contacts.append(contact)
        elif contact_type == "company_social" and _valid_url(value):
            accepted_contacts.append(contact)

    raw_contact_research = _merge_contact_research(candidate.get("contact_research"), None)
    contact_attempted = bool(raw_contact_research["attempted"] or verified_emails)
    reported_email_status = raw_contact_research["email_status"]
    if verified_emails:
        email_status = "verified"
    elif contact_attempted and reported_email_status == "verified":
        email_status = "conflict"
    elif contact_attempted and reported_email_status == "conflict":
        email_status = "conflict"
    elif contact_attempted:
        email_status = "not_found"
    else:
        email_status = "not_attempted"
    contact_research = {
        **raw_contact_research,
        "attempted": contact_attempted,
        "email_status": email_status,
    }

    authenticity = 0
    authenticity += 8 if "official_website" in source_types else 0
    authenticity += 8 if source_types & {"corporate_registry", "sec_filing"} else 0
    authenticity += 6 if "customs_shipment" in source_types else 0
    authenticity += 4 if source_types & {"procurement", "trade_show", "industry_directory"} else 0
    authenticity += 6 if len(source_domains) >= 3 else 4 if len(source_domains) >= 2 else 0
    authenticity += 2 if official_email else 0
    authenticity = min(30, authenticity)

    direct = [item for item in evidence if item["source_type"] in DIRECT_DEMAND_TYPES]
    indirect = [item for item in evidence if item["source_type"] in {"product_page", "marketplace", "official_website", "trade_show", "industry_directory", "news"}]
    direct_values = {"exact": 18, "strong": 15, "broad": 8, "weak": 3, "unrelated": 0}
    indirect_values = {"exact": 10, "strong": 8, "broad": 4, "weak": 1, "unrelated": 0}
    relevance_signals = sorted(
        [direct_values[item["product_relevance"]] for item in direct]
        + [indirect_values[item["product_relevance"]] for item in indirect],
        reverse=True,
    )
    relevance = relevance_signals[0] if relevance_signals else 0
    relevance += round(relevance_signals[1] * 0.4) if len(relevance_signals) > 1 else 0
    roles = {str(role).casefold() for role in candidate.get("business_roles") or []}
    relevance += 2 if roles & {"importer", "distributor", "wholesaler", "retailer", "brand", "procurement"} else 0
    relevance = min(25, relevance)

    parsed_demand_dates = [(item, _parse_date(item.get("event_date"))) for item in direct]
    future_dates = [event_date for _, event_date in parsed_demand_dates if event_date and event_date > as_of]
    dated_demand = [(item, event_date) for item, event_date in parsed_demand_dates if event_date and event_date <= as_of]
    recent_date = max((event_date for _, event_date in dated_demand), default=None)
    freshness = 0
    window_days = round(timeframe_months * 365.25 / 12)
    if recent_date:
        age = (as_of - recent_date).days
        if age <= window_days:
            if age <= 90:
                freshness = 15
            elif age <= 180:
                freshness = 13
            elif age <= 365:
                freshness = 10
            else:
                freshness = 7

    contactability = min(15, (3 if website_domain else 0) + (7 if official_email else 3 if public_email else 0) + (2 if phone else 0) + (3 if contact_page else 0))
    commercial_fit = max((ROLE_SCORES.get(role, 0) for role in roles), default=0)
    completeness = sum((
        bool(candidate.get("company")), bool(candidate.get("country")), bool(website_domain),
        bool(accepted_contacts), bool(evidence and any(item.get("summary") for item in evidence)),
    ))

    risk_flags = list(dict.fromkeys(str(flag) for flag in candidate.get("risk_flags") or []))
    penalty = sum(RISK_PENALTIES.get(flag, 5) for flag in risk_flags)
    gaps: list[str] = []
    if email_status == "not_attempted":
        penalty += 5
        gaps.append("未完成联系方式补全")
    elif email_status == "not_found":
        gaps.append("已完成联系方式补全，但未找到可验证邮箱")
    elif email_status == "conflict":
        penalty += 5
        gaps.append("联系方式补全状态与可验证邮箱不一致")
    if len(source_domains) < 2:
        penalty += 8
        gaps.append("少于 2 个独立来源")
    if not direct:
        penalty += 12
        gaps.append("缺少公司级海关、采购或买家需求证据")
    if not recent_date:
        penalty += 5
        gaps.append("缺少带日期的公司级需求证据")
    elif (as_of - recent_date).days > window_days:
        penalty += 8
        gaps.append("公司级需求证据早于请求时间范围")
    if future_dates:
        penalty += 10
        gaps.append("存在晚于研究基准日的证据日期")
    if not (source_types & IDENTITY_TYPES):
        gaps.append("缺少官网或注册信息验证")
    if not (official_email or contact_page):
        gaps.append("缺少官网可验证的业务联系方式")

    dimensions = {
        "authenticity": authenticity,
        "relevance": relevance,
        "freshness": freshness,
        "contactability": contactability,
        "commercial_fit": commercial_fit,
        "completeness": completeness,
        "risk_penalty": penalty,
    }
    total = max(0, min(100, sum(value for key, value in dimensions.items() if key != "risk_penalty") - penalty))
    if total >= 80 and authenticity >= 20 and relevance >= 15 and len(source_domains) >= 2:
        confidence = "high"
    elif total >= 65 and authenticity >= 15 and relevance >= 10 and len(source_domains) >= 2:
        confidence = "medium"
    elif total >= 50:
        confidence = "review"
    else:
        confidence = "insufficient"
    stable_key = _dedupe_key(candidate)
    candidate_id = "lead-" + hashlib.sha256(stable_key.encode("utf-8")).hexdigest()[:10]
    return {
        **candidate,
        "candidate_id": candidate_id,
        "website": website if website_domain else "",
        "contacts": accepted_contacts,
        "contact_research": contact_research,
        "email_status": email_status,
        "verified_emails": list(dict.fromkeys(verified_emails)),
        "evidence": evidence,
        "dimensions": dimensions,
        "score": total,
        "confidence": confidence,
        "independent_sources": len(source_domains),
        "most_recent_demand_date": recent_date.isoformat() if recent_date else "",
        "gaps": gaps,
        "risk_flags": risk_flags,
    }


def _md_text(value: Any) -> str:
    escaped = html.escape(str(value or ""), quote=False)
    return escaped.replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()


def _md_link_text(value: Any) -> str:
    return _md_text(value).replace("[", "\\[").replace("]", "\\]")


def _markdown_report(request: dict[str, Any], ranked: list[dict[str, Any]]) -> str:
    confidence_labels = {"high": "高", "medium": "中", "review": "需复核", "insufficient": "证据不足"}
    email_status_labels = {
        "verified": "已验证",
        "not_found": "已搜索未找到",
        "conflict": "状态冲突",
        "not_attempted": "未补全",
    }
    lines = [
        "## 潜在客户候选（尚未写入客户库）",
        "",
        f"- 产品：{_md_text(request['product'])}",
        f"- 目标市场：{_md_text(request.get('target_country')) or '未限定'}",
        f"- 时间范围：近 {request['timeframe_months']} 个月",
        f"- 候选数量：{len(ranked)}",
        "",
        "| 排名 | 公司 | 总分 | 真实性 | 相关性 | 时效性 | 可联系性 | 邮箱 | 置信度 |",
        "|---:|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for index, item in enumerate(ranked, 1):
        dimensions = item["dimensions"]
        lines.append(
            f"| {index} | {_md_text(item['company'])} | {item['score']} | {dimensions['authenticity']}/30 | "
            f"{dimensions['relevance']}/25 | {dimensions['freshness']}/15 | {dimensions['contactability']}/15 | "
            f"{email_status_labels[item['email_status']]} | {confidence_labels[item['confidence']]} |"
        )
    for index, item in enumerate(ranked, 1):
        lines.extend([
            "",
            f"### {index}. {_md_text(item['company'])} · {item['candidate_id']}",
            "",
            f"- 国家：{_md_text(item.get('country')) or '未确认'}",
            f"- 官网：{_md_text(item.get('website')) or '未确认'}",
            f"- 角色：{_md_text('、'.join(item.get('business_roles') or [])) or '未确认'}",
            f"- 最近需求证据：{item.get('most_recent_demand_date') or '未取得带日期证据'}",
            f"- 邮箱补全：{email_status_labels[item['email_status']]}"
            + (f"（{_md_text('、'.join(item.get('verified_emails') or []))}）" if item.get("verified_emails") else ""),
            f"- 独立来源：{item['independent_sources']} 个；风险扣分：{item['dimensions']['risk_penalty']}",
            f"- 评分明细：真实性 {item['dimensions']['authenticity']}/30；相关性 {item['dimensions']['relevance']}/25；时效性 {item['dimensions']['freshness']}/15；可联系性 {item['dimensions']['contactability']}/15；商业匹配 {item['dimensions']['commercial_fit']}/10；信息完整度 {item['dimensions']['completeness']}/5",
        ])
        visible_contacts = [contact for contact in item.get("contacts") or [] if isinstance(contact, dict) and contact.get("public_business_contact")]
        if visible_contacts:
            contact_items = []
            visible_contacts.sort(key=lambda contact: (str(contact.get("type")) != "email", str(contact.get("value"))))
            contact_type_labels = {"email": "邮箱", "phone": "电话", "whatsapp": "WhatsApp", "contact_page": "联系页面", "company_social": "企业社媒"}
            for contact in visible_contacts[:5]:
                source_url = str(contact.get("source_url") or "")
                contact_type = contact_type_labels.get(str(contact.get("type") or ""), "联系方式")
                contact_items.append(f"{contact_type} [{_md_link_text(contact.get('value'))}](<{source_url}>)")
            lines.append("- 公开业务联系方式：" + "；".join(contact_items))
        else:
            lines.append("- 公开业务联系方式：未找到")
        lines.extend(["", "证据："])
        for evidence in item.get("evidence")[:4]:
            date_text = f"，{evidence.get('event_date')}" if evidence.get("event_date") else ""
            summary = f" — {_md_text(evidence.get('summary'))}" if evidence.get("summary") else ""
            lines.append(f"- [{_md_link_text(evidence.get('title'))}](<{evidence.get('url')}>)（{evidence.get('source_type')}{date_text}）{summary}")
        if not item.get("evidence"):
            lines.append("- 无可接受的原始页面证据")
        if item.get("gaps") or item.get("risk_flags"):
            lines.append("- 待核实：" + "；".join([*item.get("gaps", []), *item.get("risk_flags", [])]))
    lines.extend([
        "",
        "没有候选客户被自动添加。请回复要添加的排名或候选 ID，例如：`添加 1、3`。添加前仍会检查客户库重复记录。",
    ])
    return "\n".join(lines)


def score_lead_batch(research_request: dict[str, Any], candidates: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    if not isinstance(research_request, dict):
        raise ValueError("research_request must be an object.")
    product = str(research_request.get("product") or "").strip()
    if not product:
        raise ValueError("research_request.product is required.")
    if not isinstance(candidates, list) or not candidates:
        raise ValueError("Provide at least one candidate.")
    if len(candidates) > 50:
        raise ValueError("A research batch may contain at most 50 candidates.")
    timeframe_months = _as_int(research_request.get("timeframe_months"), 12, 1, 60)
    max_results = _as_int(research_request.get("max_results"), 10, 1, 25)
    as_of = _parse_date(research_request.get("as_of_date")) or date.today()
    request = {
        "product": product,
        "target_country": str(research_request.get("target_country") or "").strip(),
        "timeframe_months": timeframe_months,
        "max_results": max_results,
        "as_of_date": as_of.isoformat(),
    }
    merged = _merge_candidates(candidates)
    ranked = sorted(
        (_score_candidate(candidate, as_of, timeframe_months) for candidate in merged),
        key=lambda item: (-int(item["score"]), str(item["company"]).casefold()),
    )[:max_results]
    return request, ranked, len(candidates) - len(merged)


def rank_lead_candidates(research_request: dict[str, Any], candidates: list[dict[str, Any]]) -> CallToolResult:
    request, ranked, deduplicated = score_lead_batch(research_request, candidates)
    compact = [{
        "rank": index,
        "candidate_id": item["candidate_id"],
        "company": item["company"],
        "website": item["website"],
        "score": item["score"],
        "confidence": item["confidence"],
        "email_status": item["email_status"],
        "verified_emails": item["verified_emails"],
        "contacts": item["contacts"],
        "contact_research": item["contact_research"],
        "dimensions": item["dimensions"],
        "risk_flags": item["risk_flags"],
        "gaps": item["gaps"],
    } for index, item in enumerate(ranked, 1)]
    return CallToolResult(
        structuredContent={
            "status": "ranked_not_saved",
            "request": request,
            "candidate_count": len(ranked),
            "deduplicated_count": deduplicated,
            "ranked": compact,
        },
        content=[TextContent(type="text", text=_markdown_report(request, ranked))],
    )


def register_lead_research(server: FastMCP) -> None:
    @server.tool(
        title="Rank verified and contact-enriched potential customers",
        description="Deduplicate and deterministically rank researched B2B lead candidates, retaining verified public email and contact-enrichment status in structured results. This tool does not browse, send messages, or write customers.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True),
        structured_output=True,
    )
    def lead_rank_candidates(research_request: dict[str, Any], candidates: list[dict[str, Any]]) -> CallToolResult:
        return rank_lead_candidates(research_request, candidates)
