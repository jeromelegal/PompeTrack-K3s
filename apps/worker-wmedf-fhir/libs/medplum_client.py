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
            detail = self._operation_outcome_detail(response)
            suffix = f": {detail}" if detail else ""
            raise RuntimeError(f"Medplum HTTP {response.status_code} sur {method} {resource_type}{suffix}")
        return response

    @staticmethod
    def _operation_outcome_detail(response: requests.Response) -> str:
        """Return concise FHIR diagnostics without logging the rejected resource body."""
        try:
            outcome = response.json()
        except ValueError:
            return ""
        if not isinstance(outcome, dict) or outcome.get("resourceType") != "OperationOutcome":
            return ""

        details = []
        for issue in outcome.get("issue", []):
            if not isinstance(issue, dict):
                continue
            fragments = []
            code = issue.get("code")
            if isinstance(code, str):
                fragments.append(code)
            diagnostic = issue.get("diagnostics")
            if isinstance(diagnostic, str) and diagnostic:
                fragments.append(diagnostic)
            issue_details = issue.get("details")
            detail_text = issue_details.get("text") if isinstance(issue_details, dict) else None
            if isinstance(detail_text, str) and detail_text:
                fragments.append(detail_text)
            expression = issue.get("expression") or issue.get("location") or []
            if isinstance(expression, list):
                expression = ",".join(item for item in expression if isinstance(item, str))
            if isinstance(expression, str) and expression:
                fragments.append(f"champ={expression}")
            if fragments:
                details.append(": ".join(fragments))
        return " | ".join(details)[:500]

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
            resource for resource in ("CodeSystem", "Device", "DeviceUseStatement", "DocumentReference", "Observation")
            if declared[resource].get("conditionalCreate") is not True
        ]
        if conditional_missing:
            raise RuntimeError(
                "L'instance Medplum n'annonce pas conditionalCreate pour: "
                + ", ".join(conditional_missing)
            )
        code_system_interactions = {item.get("code") for item in declared["CodeSystem"].get("interaction", [])}
        missing_code_system = {"create", "search-type"} - code_system_interactions
        if missing_code_system:
            raise RuntimeError(
                "L'instance Medplum n'annonce pas les interactions CodeSystem requises "
                "(create et recherche conditionnelle): "
                + ", ".join(sorted(missing_code_system))
            )

        provenance_interactions = {item.get("code") for item in declared["Provenance"].get("interaction", [])}
        missing_provenance = {"create", "read", "search-type"} - provenance_interactions
        if missing_provenance:
            raise RuntimeError(
                "L'instance Medplum n'annonce pas les interactions Provenance requises: "
                + ", ".join(sorted(missing_provenance))
            )

    def search(self, resource_type: str, params: dict[str, Any]) -> dict[str, Any]:
        response = self._request(
            "GET",
            resource_type,
            params=params,
            headers={"Accept": "application/fhir+json"},
        )
        try:
            bundle = response.json()
        except ValueError as exc:
            raise RuntimeError(f"Medplum n'a pas renvoyé un Bundle {resource_type} valide") from exc
        if bundle.get("resourceType") != "Bundle":
            raise RuntimeError(f"La recherche Medplum {resource_type} n'a pas renvoyé un Bundle")
        return bundle

    @staticmethod
    def _provenance_version_values(resource: dict[str, Any]) -> dict[str, str]:
        return {
            extension.get("url", "").rsplit("/", 1)[-1]: extension["valueString"]
            for extension in resource.get("extension", [])
            if isinstance(extension.get("valueString"), str)
        }

    def _matching_provenance(self, resource: dict[str, Any]) -> list[dict[str, Any]]:
        targets = resource.get("target") or []
        document_reference = next(
            (item.get("reference") for item in targets if str(item.get("reference", "")).startswith("DocumentReference/")),
            None,
        )
        if not document_reference:
            raise ValueError("La Provenance WMEDF doit cibler son DocumentReference")
        expected = self._provenance_version_values(resource)
        required_versions = {
            "wmedf-session-id",
            "wmedf-worker-version",
            "wmedf-decoder-version",
            "wmedf-schema-version",
            "wmedf-mapping-version",
        }
        if not required_versions.issubset(expected):
            missing = sorted(required_versions - expected.keys())
            raise ValueError("Extensions de version Provenance manquantes: " + ", ".join(missing))
        bundle = self.search("Provenance", {"target": document_reference, "_count": 100})
        matches = []
        for entry in bundle.get("entry", []):
            candidate = entry.get("resource") or {}
            if candidate.get("resourceType") != "Provenance":
                continue
            values = self._provenance_version_values(candidate)
            if all(values.get(key) == value for key, value in expected.items()):
                matches.append(candidate)
        return matches

    def upsert_provenance(self, resource: dict[str, Any]) -> str:
        """Create Provenance once per session and transformation version.

        Provenance has no business identifier in FHIR R4, so use its standard
        target search and version extensions to find an existing record.
        """
        if resource.get("resourceType") != "Provenance":
            raise ValueError("upsert_provenance exige une ressource Provenance")
        matches = self._matching_provenance(resource)
        if len(matches) > 1:
            raise RuntimeError(f"Plusieurs Provenance WMEDF existent pour la même version (matches={len(matches)})")
        if matches:
            resource_id = matches[0].get("id")
            if not resource_id:
                raise RuntimeError("La Provenance WMEDF trouvée n'a pas d'ID")
            return str(resource_id)

        to_create = dict(resource)
        to_create.pop("id", None)
        response = self._request("POST", "Provenance", json=to_create)
        resource_id = self._resource_id(response, "Provenance")
        if resource_id:
            return resource_id

        # If the server omits Location and the response resource, resolve the
        # created ID from the same standard target search before reporting failure.
        matches = self._matching_provenance(resource)
        if len(matches) == 1 and matches[0].get("id"):
            return str(matches[0]["id"])
        raise RuntimeError("Medplum n'a pas renvoyé l'ID de la Provenance créée")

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
