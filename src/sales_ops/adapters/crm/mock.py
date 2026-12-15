"""Stateful in-memory Mock CRM adapter keyed by tenant_id."""

from collections import defaultdict
from threading import Lock
from typing import Any


class MockCRMAdapter:
    """In-memory HubSpot-compatible CRM store for local demos and tests."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._seq = 0
        self.contacts: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        self.notes: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.deals: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}_{self._seq:04d}"

    def upsert_contact(
        self, *, tenant_id: str, email: str, properties: dict[str, Any]
    ) -> dict[str, Any]:
        norm_email = email.lower()
        with self._lock:
            existing = self.contacts[tenant_id].get(norm_email)
            if existing:
                existing["properties"].update(properties)
                return {
                    "contact_id": existing["contact_id"],
                    "action": "updated",
                    "properties": dict(existing["properties"]),
                }

            contact_id = self._next_id("hs_contact")
            record = {
                "contact_id": contact_id,
                "email": norm_email,
                "properties": dict(properties),
            }
            self.contacts[tenant_id][norm_email] = record
            return {
                "contact_id": contact_id,
                "action": "created",
                "properties": dict(record["properties"]),
            }

    def create_note(
        self,
        *,
        tenant_id: str,
        contact_id: str | None,
        deal_id: str | None,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            note_id = self._next_id("hs_note")
            record = {
                "note_id": note_id,
                "contact_id": contact_id,
                "deal_id": deal_id,
                "properties": dict(properties),
            }
            self.notes[tenant_id].append(record)
            return {"note_id": note_id, "action": "created", "properties": dict(properties)}

    def create_deal(
        self,
        *,
        tenant_id: str,
        contact_id: str | None,
        properties: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            deal_id = self._next_id("hs_deal")
            record = {
                "deal_id": deal_id,
                "contact_id": contact_id,
                "properties": dict(properties),
            }
            self.deals[tenant_id].append(record)
            return {"deal_id": deal_id, "action": "created", "properties": dict(properties)}
