"""Apollo.io enrichment adapter using v1 People Match and Organization Enrich APIs."""

import time
from typing import Any

import httpx

from sales_ops.schemas.lead import EnrichedProfile, InboundLeadEvent


class ApolloEnrichmentAdapter:
    """Enriches lead and company attributes via Apollo REST API."""

    BASE_URL = "https://api.apollo.io/api/v1"

    def __init__(self, api_key: str, timeout: float = 15.0, max_retries: int = 2) -> None:
        self._api_key = api_key
        self._timeout = timeout
        self._max_retries = max_retries

    def enrich_lead(self, lead: InboundLeadEvent) -> EnrichedProfile:
        domain = lead.domain or (lead.email.split("@", 1)[1] if "@" in lead.email else "")
        headers = {
            "Content-Type": "application/json",
            "Cache-Control": "no-cache",
            "X-Api-Key": self._api_key,
        }

        person_data: dict[str, Any] = {}
        org_data: dict[str, Any] = {}

        with httpx.Client(timeout=self._timeout) as client:
            person_resp = self._post_with_retry(
                client,
                f"{self.BASE_URL}/people/match",
                headers=headers,
                json={
                    "email": lead.email,
                    "name": lead.full_name,
                    "organization_name": lead.company,
                },
            )
            person_data = person_resp.get("person") or {}

            if domain:
                org_resp = self._get_with_retry(
                    client,
                    f"{self.BASE_URL}/organizations/enrich",
                    headers=headers,
                    params={"domain": domain},
                )
                org_data = org_resp.get("organization") or {}

        org_from_person = person_data.get("organization") or {}
        merged_org = {**org_from_person, **org_data}

        return EnrichedProfile(
            company_name=merged_org.get("name") or lead.company,
            domain=merged_org.get("primary_domain") or domain or "unknown",
            industry=merged_org.get("industry") or "Unknown",
            employee_count=int(merged_org.get("estimated_num_employees") or 0),
            annual_revenue_usd=merged_org.get("annual_revenue"),
            role_title=person_data.get("title") or lead.title or "Unknown",
            seniority=person_data.get("seniority") or "Unknown",
            location=", ".join(
                p for p in [person_data.get("city"), person_data.get("country")] if p
            )
            or "Unknown",
            tech_stack=list(merged_org.get("technology_names") or [])[:10],
            summary=merged_org.get("short_description") or "",
            sources=["apollo"],
        )

    def _post_with_retry(
        self,
        client: httpx.Client,
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
    ) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            resp = client.post(url, headers=headers, json=json)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self._max_retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return dict(resp.json())
        return {}

    def _get_with_retry(
        self,
        client: httpx.Client,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, Any],
    ) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            resp = client.get(url, headers=headers, params=params)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self._max_retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return dict(resp.json())
        return {}
