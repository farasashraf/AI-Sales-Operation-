"""HubSpot CRM v3 REST adapter for contacts, notes, and deals."""

from datetime import UTC, datetime
from typing import Any

import httpx


class HubSpotCRMAdapter:
    """HubSpot v3 API client using private-app / OAuth bearer tokens."""

    BASE_URL = "https://api.hubapi.com"

    def __init__(self, access_token: str, timeout: float = 15.0) -> None:
        self._headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        self._timeout = timeout

    def upsert_contact(
        self, *, tenant_id: str, email: str, properties: dict[str, Any]
    ) -> dict[str, Any]:
        props = {**properties, "email": email}
        with httpx.Client(timeout=self._timeout) as client:
            search_resp = client.post(
                f"{self.BASE_URL}/crm/v3/objects/contacts/search",
                headers=self._headers,
                json={
                    "filterGroups": [
                        {
                            "filters": [
                                {"propertyName": "email", "operator": "EQ", "value": email}
                            ]
                        }
                    ],
                    "limit": 1,
                },
            )
            search_resp.raise_for_status()
            results = search_resp.json().get("results", [])

            if results:
                contact_id = str(results[0]["id"])
                patch_resp = client.patch(
                    f"{self.BASE_URL}/crm/v3/objects/contacts/{contact_id}",
                    headers=self._headers,
                    json={"properties": props},
                )
                patch_resp.raise_for_status()
                return {
                    "contact_id": contact_id,
                    "action": "updated",
                    "properties": props,
                }

            create_resp = client.post(
                f"{self.BASE_URL}/crm/v3/objects/contacts",
                headers=self._headers,
                json={"properties": props},
            )
            create_resp.raise_for_status()
            created = create_resp.json()
            return {
                "contact_id": str(created["id"]),
                "action": "created",
                "properties": props,
            }

    def create_note(
        self,
        *,
        tenant_id: str,
        contact_id: str | None,
        deal_id: str | None,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        props = dict(properties)
        props.setdefault("hs_timestamp", datetime.now(UTC).isoformat())

        associations: list[dict[str, Any]] = []
        if contact_id:
            associations.append(
                {
                    "to": {"id": contact_id},
                    "types": [
                        {
                            "associationCategory": "HUBSPOT_DEFINED",
                            "associationTypeId": 202,
                        }
                    ],
                }
            )
        if deal_id:
            associations.append(
                {
                    "to": {"id": deal_id},
                    "types": [
                        {
                            "associationCategory": "HUBSPOT_DEFINED",
                            "associationTypeId": 214,
                        }
                    ],
                }
            )

        body: dict[str, Any] = {"properties": props}
        if associations:
            body["associations"] = associations

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self.BASE_URL}/crm/v3/objects/notes",
                headers=self._headers,
                json=body,
            )
            resp.raise_for_status()
            created = resp.json()
            return {"note_id": str(created["id"]), "action": "created", "properties": props}

    def create_deal(
        self,
        *,
        tenant_id: str,
        contact_id: str | None,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"properties": properties}
        if contact_id:
            body["associations"] = [
                {
                    "to": {"id": contact_id},
                    "types": [
                        {
                            "associationCategory": "HUBSPOT_DEFINED",
                            "associationTypeId": 3,
                        }
                    ],
                }
            ]

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self.BASE_URL}/crm/v3/objects/deals",
                headers=self._headers,
                json=body,
            )
            resp.raise_for_status()
            created = resp.json()
            return {"deal_id": str(created["id"]), "action": "created", "properties": properties}
