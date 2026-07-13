from __future__ import annotations

import unittest

from trade_helper.lead_research import rank_lead_candidates


class LeadResearchTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.request = {
            "product": "synthetic fiber blankets",
            "target_country": "United States",
            "timeframe_months": 12,
            "max_results": 10,
            "as_of_date": "2026-07-13",
        }
        self.strong = {
            "company": "Verified Blanket Importer LLC",
            "country": "United States",
            "website": "https://verified.example",
            "business_roles": ["importer", "distributor"],
            "contacts": [{
                "type": "email",
                "value": "sourcing@verified.example",
                "source_url": "https://verified.example/contact",
                "public_business_contact": True,
                "verification_status": "verified_official_domain",
                "business_role": "sourcing",
                "last_verified_date": "2026-07-13",
            }],
            "contact_research": {
                "attempted": True,
                "searched_at": "2026-07-13",
                "email_status": "verified",
                "channels_checked": ["official_website", "search_engine"],
                "pages_checked": ["https://verified.example/contact"],
            },
            "evidence": [
                {
                    "source_type": "customs_shipment",
                    "url": "https://customs.example/shipments/1",
                    "title": "Recent blanket shipment",
                    "event_date": "2026-05-01",
                    "product_relevance": "exact",
                    "summary": "Consignee received synthetic blankets.",
                },
                {
                    "source_type": "official_website",
                    "url": "https://verified.example/about",
                    "title": "Official company site",
                    "product_relevance": "strong",
                    "summary": "Company distributes home textile products.",
                },
                {
                    "source_type": "corporate_registry",
                    "url": "https://registry.example/entities/verified",
                    "title": "Company registry",
                    "product_relevance": "unrelated",
                    "summary": "Legal entity is active.",
                },
            ],
            "risk_flags": [],
        }
        self.weak = {
            "company": "Unverified Marketplace Seller",
            "country": "United States",
            "website": "https://seller.example",
            "business_roles": ["retailer"],
            "contacts": [],
            "contact_research": {
                "attempted": True,
                "searched_at": "2026-07-13",
                "email_status": "not_found",
                "channels_checked": ["official_website"],
                "pages_checked": ["https://seller.example/contact"],
            },
            "evidence": [{
                "source_type": "product_page",
                "url": "https://seller.example/blanket",
                "title": "Blanket product page",
                "product_relevance": "broad",
                "summary": "A blanket is listed for sale.",
            }],
            "risk_flags": ["website_unverified"],
        }

    def test_evidence_driven_ranking_prefers_verified_recent_buyer(self) -> None:
        result = rank_lead_candidates(self.request, [self.weak, self.strong])
        ranked = result.structuredContent["ranked"]
        self.assertEqual("Verified Blanket Importer LLC", ranked[0]["company"])
        self.assertEqual("high", ranked[0]["confidence"])
        self.assertGreaterEqual(ranked[0]["score"], 80)
        self.assertEqual("verified", ranked[0]["email_status"])
        self.assertEqual(["sourcing@verified.example"], ranked[0]["verified_emails"])
        self.assertEqual("sourcing@verified.example", ranked[0]["contacts"][0]["value"])
        self.assertEqual("insufficient", ranked[1]["confidence"])
        self.assertEqual("not_found", ranked[1]["email_status"])
        self.assertIn("尚未写入客户库", result.content[0].text)
        self.assertIn("sourcing@verified.example", result.content[0].text)
        self.assertIn("https://customs.example/shipments/1", result.content[0].text)
        self.assertIn("添加 1、3", result.content[0].text)

    def test_duplicate_domains_merge_before_ranking(self) -> None:
        duplicate = {
            "company": "Verified Blanket Importer",
            "country": "United States",
            "website": "https://www.verified.example/contact",
            "business_roles": ["wholesaler"],
            "contacts": [{
                "type": "contact_page",
                "value": "https://verified.example/contact",
                "source_url": "https://verified.example/contact",
                "public_business_contact": True,
            }],
            "evidence": [],
            "risk_flags": [],
        }
        result = rank_lead_candidates(self.request, [self.strong, duplicate])
        self.assertEqual(1, result.structuredContent["candidate_count"])
        self.assertEqual(1, result.structuredContent["deduplicated_count"])

    def test_invalid_candidate_fails_without_inventing_identity(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing company"):
            rank_lead_candidates(self.request, [{"website": "https://unknown.example"}])

    def test_stale_demand_is_penalized_for_requested_window(self) -> None:
        stale = {
            **self.strong,
            "company": "Stale Blanket Importer LLC",
            "website": "https://stale.example",
            "contacts": [],
            "evidence": [
                {**self.strong["evidence"][0], "event_date": "2025-01-01"},
                {**self.strong["evidence"][1], "url": "https://stale.example/about"},
            ],
        }
        result = rank_lead_candidates(self.request, [stale])
        ranked = result.structuredContent["ranked"][0]
        self.assertEqual(0, ranked["dimensions"]["freshness"])
        self.assertIn("公司级需求证据早于请求时间范围", ranked["gaps"])

    def test_search_result_pages_do_not_count_as_evidence(self) -> None:
        search_only = {
            "company": "Search Snippet LLC",
            "country": "United States",
            "website": "https://snippet.example",
            "business_roles": ["importer"],
            "contacts": [],
            "evidence": [{
                "source_type": "customs_shipment",
                "url": "https://www.google.com/search?q=snippet+blanket+importer",
                "title": "Google results",
                "event_date": "2026-06-01",
                "product_relevance": "exact",
                "summary": "Search snippet only.",
            }],
            "risk_flags": [],
        }
        result = rank_lead_candidates(self.request, [search_only])
        ranked = result.structuredContent["ranked"][0]
        self.assertEqual(0, ranked["dimensions"]["authenticity"])
        self.assertIn("缺少公司级海关、采购或买家需求证据", ranked["gaps"])

    def test_mismatched_official_site_does_not_verify_identity(self) -> None:
        mismatch = {
            "company": "Mismatched Identity LLC",
            "country": "United States",
            "website": "https://claimed.example",
            "business_roles": ["distributor"],
            "contacts": [],
            "evidence": [{
                "source_type": "official_website",
                "url": "https://different.example/about",
                "title": "Different company",
                "product_relevance": "strong",
                "summary": "This page belongs to another domain.",
            }],
            "risk_flags": ["identity_conflict"],
        }
        result = rank_lead_candidates(self.request, [mismatch])
        ranked = result.structuredContent["ranked"][0]
        self.assertEqual(0, ranked["dimensions"]["authenticity"])
        self.assertIn("缺少官网或注册信息验证", ranked["gaps"])

    def test_missing_contact_enrichment_is_explicitly_penalized(self) -> None:
        incomplete = {**self.weak, "company": "Contact Pass Missing LLC"}
        incomplete.pop("contact_research")
        result = rank_lead_candidates(self.request, [incomplete])
        ranked = result.structuredContent["ranked"][0]
        self.assertEqual("not_attempted", ranked["email_status"])
        self.assertFalse(ranked["contact_research"]["attempted"])
        self.assertIn("未完成联系方式补全", ranked["gaps"])
        self.assertIn("未补全", result.content[0].text)

    def test_guessed_email_is_not_returned_as_verified_contact(self) -> None:
        guessed = {
            **self.strong,
            "company": "Guessed Email Buyer LLC",
            "website": "https://guessed.example",
            "contacts": [{
                "type": "email",
                "value": "purchasing@guessed.example",
                "source_url": "https://guessed.example/about",
                "public_business_contact": True,
                "verification_status": "pattern_inferred",
            }],
            "contact_research": {
                "attempted": True,
                "searched_at": "2026-07-13",
                "email_status": "verified",
                "channels_checked": ["official_website"],
                "pages_checked": ["https://guessed.example/about"],
            },
            "evidence": [
                {**self.strong["evidence"][0], "url": "https://customs.example/shipments/guessed"},
                {**self.strong["evidence"][1], "url": "https://guessed.example/about"},
            ],
        }
        result = rank_lead_candidates(self.request, [guessed])
        ranked = result.structuredContent["ranked"][0]
        self.assertEqual("conflict", ranked["email_status"])
        self.assertEqual([], ranked["verified_emails"])
        self.assertEqual([], ranked["contacts"])
        self.assertIn("联系方式补全状态与可验证邮箱不一致", ranked["gaps"])
        self.assertNotIn("purchasing@guessed.example", result.content[0].text)


if __name__ == "__main__":
    unittest.main()
