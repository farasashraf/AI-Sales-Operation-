"""Deterministic mock enrichment adapter for offline development and tests."""

from sales_ops.schemas.lead import EnrichedProfile, InboundLeadEvent

_KNOWN_COMPANIES: dict[str, dict] = {
    "fastgrow.io": {
        "company_name": "FastGrow Software",
        "industry": "SaaS",
        "employee_count": 140,
        "annual_revenue_usd": 18_000_000.0,
        "location": "San Francisco, US",
        "tech_stack": ["HubSpot", "Google Workspace", "Snowflake", "Slack"],
        "summary": "Series B B2B SaaS platform scaling revenue operations.",
    },
    "megacorp.com": {
        "company_name": "MegaCorp Enterprise",
        "industry": "Enterprise Software",
        "employee_count": 1200,
        "annual_revenue_usd": 240_000_000.0,
        "location": "New York, US",
        "tech_stack": ["HubSpot", "Salesforce", "Okta", "AWS", "Slack"],
        "summary": "Global enterprise software leader modernizing global RevOps.",
    },
    "tinybakery.local": {
        "company_name": "Tiny Bakery LLC",
        "industry": "Food & Beverage",
        "employee_count": 8,
        "annual_revenue_usd": 450_000.0,
        "location": "Austin, US",
        "tech_stack": ["Square", "Gmail"],
        "summary": "Local neighborhood bakery.",
    },
}


class MockEnrichmentAdapter:
    """Returns realistic deterministic profiles keyed by domain or email."""

    def enrich_lead(self, lead: InboundLeadEvent) -> EnrichedProfile:
        domain = (
            lead.domain or (lead.email.split("@", 1)[1] if "@" in lead.email else "example.com")
        ).lower()
        preset = _KNOWN_COMPANIES.get(domain)

        title = lead.title or "Operations Manager"
        lower_title = title.lower()
        if any(k in lower_title for k in ("chief", "cto", "cro", "ceo", "cfo", "cio")):
            seniority = "c_suite"
        elif "vp" in lower_title or "vice president" in lower_title:
            seniority = "vp"
        elif "director" in lower_title or "head" in lower_title:
            seniority = "director"
        else:
            seniority = "manager"

        if preset:
            return EnrichedProfile(
                company_name=preset["company_name"],
                domain=domain,
                industry=preset["industry"],
                employee_count=preset["employee_count"],
                annual_revenue_usd=preset["annual_revenue_usd"],
                role_title=title,
                seniority=seniority,
                location=preset["location"],
                tech_stack=list(preset["tech_stack"]),
                summary=preset["summary"],
                sources=["mock_apollo"],
            )

        return EnrichedProfile(
            company_name=lead.company,
            domain=domain,
            industry="SaaS" if not domain.endswith(".edu") else "Education",
            employee_count=120 if not domain.endswith(".edu") else 15,
            annual_revenue_usd=12_000_000.0 if not domain.endswith(".edu") else None,
            role_title=title,
            seniority=seniority,
            location="Remote, US",
            tech_stack=["HubSpot", "Google Workspace", "Slack"],
            summary=f"Synthesized mock profile for {lead.company} ({domain}).",
            sources=["mock_apollo"],
        )
