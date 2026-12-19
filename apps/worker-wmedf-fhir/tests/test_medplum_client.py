from __future__ import annotations

import pytest

from libs.medplum_client import MedplumFHIRClient


class FakeResponse:
    def __init__(self, payload=None, headers=None, status_code: int = 200, json_error: bool = False):
        self.payload = payload
        self.headers = headers or {}
        self.status_code = status_code
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise ValueError("not json")
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


def _provenance(mapping_version: str = "m1") -> dict:
    base = "https://medplum.phylcero.fr/StructureDefinition/"
    return {
        "resourceType": "Provenance",
        "target": [{"reference": "DocumentReference/doc-1"}],
        "extension": [
            {"url": base + "wmedf-session-id", "valueString": "session-1"},
            {"url": base + "wmedf-worker-version", "valueString": "1.0"},
            {"url": base + "wmedf-decoder-version", "valueString": "0.3"},
            {"url": base + "wmedf-schema-version", "valueString": "2"},
            {"url": base + "wmedf-mapping-version", "valueString": mapping_version},
        ],
    }


def test_conditional_create_uses_if_none_exist_and_returns_body_id(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient(base_url="https://medplum.example/fhir/R4")
    session = FakeSession([FakeResponse({"resourceType": "Device", "id": "device-1"})])
    client.session = session

    resource_id = client.conditional_create({
        "resourceType": "Device", "identifier": [{"system": "https://example.test/id", "value": "serial 42"}],
    })

    method, url, kwargs = session.calls[0]
    assert (method, url) == ("POST", "https://medplum.example/fhir/R4/Device")
    assert kwargs["headers"]["If-None-Exist"] == "identifier=https%3A%2F%2Fexample.test%2Fid%7Cserial%2042"
    assert resource_id == "device-1"


def test_conditional_create_resolves_locationless_response_by_search(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    session = FakeSession([
        FakeResponse(json_error=True),
        FakeResponse({"entry": [{"resource": {"resourceType": "Observation", "id": "obs-1"}}]}),
    ])
    client.session = session

    resource_id = client.conditional_create({
        "resourceType": "Observation", "identifier": [{"system": "https://example.test/obs", "value": "obs-1"}],
    })

    assert resource_id == "obs-1"
    assert session.calls[1][0] == "GET"
    assert session.calls[1][2]["params"]["identifier"] == "https://example.test/obs|obs-1"


def test_conditional_create_rejects_ambiguous_search_result(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    client.session = FakeSession([
        FakeResponse(json_error=True),
        FakeResponse({"entry": [
            {"resource": {"resourceType": "Device", "id": "device-1"}},
            {"resource": {"resourceType": "Device", "id": "device-2"}},
        ]}),
    ])

    with pytest.raises(RuntimeError, match="ID unique de Device"):
        client.conditional_create({
            "resourceType": "Device", "identifier": [{"system": "https://example.test/id", "value": "same"}],
        })


def test_conditional_create_requires_one_complete_identifier() -> None:
    client = MedplumFHIRClient()

    with pytest.raises(ValueError, match="un seul identifier"):
        client.conditional_create({"resourceType": "Device", "identifier": []})
    with pytest.raises(ValueError, match="incomplet"):
        client.conditional_create({"resourceType": "Device", "identifier": [{"system": "x"}]})


def test_request_includes_operation_outcome_diagnostics_on_http_error(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    client.session = FakeSession([FakeResponse({
        "resourceType": "OperationOutcome",
        "issue": [{
            "severity": "error",
            "code": "invalid",
            "diagnostics": "Patient reference not found",
            "expression": ["Device.patient"],
        }],
    }, status_code=400)])

    with pytest.raises(RuntimeError, match="Patient reference not found.*champ=Device.patient"):
        client.read("Device", "device-1")


def test_put_uses_resource_id_and_falls_back_to_that_id(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    session = FakeSession([FakeResponse({})])
    client.session = session

    assert client.put({"resourceType": "Provenance", "id": "stable-id"}) == "stable-id"
    assert session.calls[0][0:2] == ("PUT", f"{client.base_url}/Provenance/stable-id")


def test_verify_capabilities_accepts_supported_conditional_operations(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    resources = [
        {"type": name, "conditionalCreate": True}
        for name in ("CodeSystem", "Device", "DeviceUseStatement", "DocumentReference", "Observation")
    ]
    resources[0]["interaction"] = [{"code": "create"}, {"code": "search-type"}]
    resources.append({"type": "Provenance", "interaction": [
        {"code": "create"}, {"code": "read"}, {"code": "search-type"},
    ], "updateCreate": False})
    client.session = FakeSession([FakeResponse({
        "resourceType": "CapabilityStatement", "rest": [{"mode": "server", "resource": resources}],
    })])

    client.verify_capabilities()


def test_verify_capabilities_reports_missing_conditional_create(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    resources = [
        {"type": name, "conditionalCreate": name != "Observation"}
        for name in ("CodeSystem", "Device", "DeviceUseStatement", "DocumentReference", "Observation")
    ]
    resources[0]["interaction"] = [{"code": "create"}, {"code": "search-type"}]
    resources.append({"type": "Provenance", "interaction": [
        {"code": "create"}, {"code": "read"}, {"code": "search-type"},
    ], "updateCreate": False})
    client.session = FakeSession([FakeResponse({
        "resourceType": "CapabilityStatement", "rest": [{"mode": "server", "resource": resources}],
    })])

    with pytest.raises(RuntimeError, match="Observation"):
        client.verify_capabilities()


def test_upsert_provenance_reuses_matching_target_and_mapping_version(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    existing = {**_provenance(), "id": "provenance-1"}
    client.session = FakeSession([FakeResponse({"resourceType": "Bundle", "entry": [{"resource": existing}]})])

    assert client.upsert_provenance(_provenance()) == "provenance-1"
    assert len(client.session.calls) == 1
    assert client.session.calls[0][0] == "GET"
    assert client.session.calls[0][2]["params"]["target"] == "DocumentReference/doc-1"


def test_upsert_provenance_creates_when_no_matching_version_exists(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    client.session = FakeSession([
        FakeResponse({"resourceType": "Bundle", "entry": []}),
        FakeResponse({"resourceType": "Provenance", "id": "provenance-2"}),
    ])

    assert client.upsert_provenance(_provenance()) == "provenance-2"
    assert client.session.calls[1][0] == "POST"
    assert "id" not in client.session.calls[1][2]["json"]


def test_upsert_provenance_creates_new_record_for_new_mapping_version(monkeypatch) -> None:
    monkeypatch.setattr("libs.medplum_client.get_token", lambda: "token")
    client = MedplumFHIRClient()
    previous = {**_provenance("m0"), "id": "provenance-old"}
    client.session = FakeSession([
        FakeResponse({"resourceType": "Bundle", "entry": [{"resource": previous}]}),
        FakeResponse({"resourceType": "Provenance", "id": "provenance-new"}),
    ])

    assert client.upsert_provenance(_provenance("m1")) == "provenance-new"
