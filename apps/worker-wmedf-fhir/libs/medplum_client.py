from __future__ import annotations

import os
import re
from urllib.parse import quote
from typing import Any

import requests

from libs.get_medplum_token import get_token

FHIR_BASE = os.getenv(
    "FHIR_BASE",
    "http://medplum-mesh.medplum.svc.cluster.local:8103/fhir/R4",
).rstrip("/")


class MedplumFHIRClient:
    def __init__(self, base_url: str | None = None, timeout: tuple[float, float] = (10, 120)):
        self.base_url = (base_url or FHIR_BASE).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.trust_env = False

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {get_token()}",
            "Accept": "application/fhir+json",
            "Content-Type": "application/fhir+json",
        }

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        headers = self._headers()
        headers.update(kwargs.pop("headers", {}))
        response = self.session.request(
            method,
            f"{self.base_url}/{path.lstrip('/')}",
            headers=headers,
            timeout=self.timeout,
            **kwargs,
        )
        if response.status_code >= 400:
            resource_type = path.split("/", 1)[0].split("?", 1)[0]
            raise RuntimeError(f"Medplum HTTP {response.status_code} sur {method} {resource_type}")
        return response

    def verify_capabilities(self) -> None:
        """Fail early if this Medplum instance does not advertise required operations."""
        response = self._request("GET", "metadata", headers={"Accept": "application/fhir+json"})
        try:
            statement = response.json()
        except ValueError as exc:
            raise RuntimeError("CapabilityStatement Medplum non JSON") from exc
        if statement.get("resourceType") != "CapabilityStatement":
            raise RuntimeError("/metadata n'a pas renvoyé un CapabilityStatement FHIR")

        declared: dict[str, dict[str, Any]] = {}
        for rest in statement.get("rest", []):
            if rest.get("mode") == "server":
                for resource in rest.get("resource", []):
                    declared[resource.get("type", "")] = resource
        required = ("CodeSystem", "Device", "DeviceUseStatement", "DocumentReference", "Observation", "Provenance")
        missing = [resource for resource in required if resource not in declared]
        if missing:
            raise RuntimeError(f"CapabilityStatement Medplum sans ressources requises: {', '.join(missing)}")
        conditional_missing = [
            resource for resource in ("Device", "DeviceUseStatement", "DocumentReference", "Observation")
            if declared[resource].get("conditionalCreate") is not True
        ]
        if conditional_missing:
            raise RuntimeError(
                "L'instance Medplum n'annonce pas conditionalCreate pour: "
                + ", ".join(conditional_missing)
            )
        for resource_type in ("CodeSystem", "Provenance"):
            interactions = {item.get("code") for item in declared[resource_type].get("interaction", [])}
            if "update" not in interactions or declared[resource_type].get("updateCreate") is not True:
                raise RuntimeError(
                    f"L'instance Medplum n'annonce pas update/create-with-PUT pour {resource_type}"
                )

    def read(self, resource_type: str, resource_id: str) -> dict[str, Any]:
        response = self._request("GET", f"{resource_type}/{quote(resource_id, safe='')}")
        try:
            resource = response.json()
        except ValueError as exc:
            raise RuntimeError(f"Medplum n'a pas renvoyé une ressource {resource_type} valide") from exc
        if resource.get("resourceType") != resource_type:
            raise RuntimeError(f"Réponse Medplum inattendue pour {resource_type}/{resource_id}")
        return resource

    def conditional_create(self, resource: dict[str, Any]) -> str:
        resource_type = resource.get("resourceType")
        identifiers = resource.get("identifier") or []
        if not resource_type or len(identifiers) != 1:
            raise ValueError("La création conditionnelle exige un resourceType et un seul identifier")
        identifier = identifiers[0]
        system = identifier.get("system")
        value = identifier.get("value")
        if not system or not value:
            raise ValueError("L'identifier de la ressource est incomplet")
        condition = f"identifier={quote(str(system), safe='')}%7C{quote(str(value), safe='')}"
        response = self._request("POST", resource_type, headers={"If-None-Exist": condition}, json=resource)
        resource_id = self._resource_id(response, resource_type)
        if resource_id:
            return resource_id

        # Some server implementations omit Location on a conditional-create
        # response. Resolve the identifier after creation instead of retrying POST.
        search = self._request(
            "GET",
            resource_type,
            params={"identifier": f"{system}|{value}", "_count": 2},
            headers={"Accept": "application/fhir+json"},
        )
        try:
            entries = search.json().get("entry", [])
        except ValueError as exc:
            raise RuntimeError(f"Impossible de résoudre {resource_type} créé conditionnellement") from exc
        matches = [entry.get("resource", {}).get("id") for entry in entries if entry.get("resource", {}).get("resourceType") == resource_type]
        matches = [match for match in matches if match]
        if len(matches) != 1:
            raise RuntimeError(f"Impossible de déterminer l'ID unique de {resource_type} (matches={len(matches)})")
        return matches[0]

    def put(self, resource: dict[str, Any]) -> str:
        resource_type = resource.get("resourceType")
        resource_id = resource.get("id")
        if not resource_type or not resource_id:
            raise ValueError("PUT FHIR exige resourceType et id")
        response = self._request(
            "PUT", f"{resource_type}/{quote(resource_id, safe='')}", json=resource
        )
        return self._resource_id(response, resource_type) or resource_id

    @staticmethod
    def _resource_id(response: requests.Response, resource_type: str) -> str | None:
        try:
            body = response.json()
            if body.get("resourceType") == resource_type and body.get("id"):
                return str(body["id"])
        except ValueError:
            pass
        location = response.headers.get("Location") or response.headers.get("Content-Location")
        if not location:
            return None
        match = re.search(rf"(?:^|/){re.escape(resource_type)}/([A-Za-z0-9.-]+)(?:/_history/[^/?#]+)?(?:[?#]|$)", location)
        return match.group(1) if match else None
