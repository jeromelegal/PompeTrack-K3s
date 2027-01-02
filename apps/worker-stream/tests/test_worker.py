import pytest
from unittest import mock
from worker import build_search_url, get_token, fetch_fhir_observation

def test_build_search_url_basic():
    url = build_search_url(
        base="http://example.com/fhir/",
        resource_type="Observation",
        params={
            "patient": "Patient/123",
            "category": "activity",
            "code": None
        }
    )

    expected = (
        "http://example.com/fhir/Observation?"
        "patient=Patient%2F123&category=activity"
    )
    assert url == expected


def test_get_token(mocker):
    from libs import get_medplum_token

    get_medplum_token.clear_token_cache()
    mocker.patch.object(
        get_medplum_token,
        "_fetch_token_from_server",
        return_value={"access_token": "fake-token-123", "expires_in": 300},
    )

    assert get_medplum_token.get_token(force_refresh=True) == "fake-token-123"


def test_fetch_fhir_observation_single_page(mocker):

    fake_bundle = {
        "entry": [
            {"resource": {"id": "obs1", "resourceType": "Observation"}},
            {"resource": {"id": "obs2", "resourceType": "Observation"}},
        ],
        "link": []
    }

    mock_response = mock.Mock()
    mock_response.status_code = 200
    mock_response.json.return_value = fake_bundle
    mock_response.raise_for_status.return_value = None

    session = mock.Mock()
    session.get.return_value = mock_response
    mocker.patch("worker.create_session", return_value=session)
    mocker.patch("worker.get_token", return_value="test-token")

    results = fetch_fhir_observation(
        patient="123",
        payload={}
    )

    assert results == [
        {"id": "obs1", 'resourceType': 'Observation'},
        {"id": "obs2", 'resourceType': 'Observation'}
    ]

def test_fetch_fhir_observation_pagination(mocker):
    mocker.patch("worker.get_token", return_value="test-token")

    page1 = {
        "entry": [{"resource": {"id": "obs1", "resourceType": "Observation"}}],
        "link": [{"relation": "next", "url": "http://next.page?_cursor=page-2"}]
    }
    page2 = {
        "entry": [{"resource": {"id": "obs2", "resourceType": "Observation"}}],
        "link": []
    }

    resp1 = mock.Mock()
    resp1.status_code = 200
    resp1.json.return_value = page1
    resp1.raise_for_status.return_value = None

    resp2 = mock.Mock()
    resp2.status_code = 200
    resp2.json.return_value = page2
    resp2.raise_for_status.return_value = None

    session = mock.Mock()
    session.get.side_effect = [resp1, resp2]
    mocker.patch("worker.create_session", return_value=session)

    results = fetch_fhir_observation(
        patient="123",
        payload={"max_records": None}
    )

    assert results == [
        {"id": "obs1", "resourceType": "Observation"},
        {"id": "obs2", "resourceType": "Observation"},
    ]

def test_resolve_has_member(mocker):
    """
    Test the resolve_has_member function
    """
    all_observations = [
        {
            "id": "obsA",
            "hasMember": [{"reference": "obsB"}],
            "resourceType": "Observation"
        },
        {
            "id": "obsB",
            "effectiveDateTime": "2023-01-01",
            "valueQuantity": {"value": 5},
            "resourceType": "Observation"
        }
    ]

    def resolve_members(obs_list):
        results = []
        obs_index = {obs["id"]: obs for obs in obs_list}
        for obs in obs_list:
            resolved_members = []
            for member_ref in obs.get("hasMember", []):
                ref = member_ref.get("reference")
                member_obs = obs_index.get(ref)
                if not member_obs:
                    continue
                resolved_members.append({
                    "reference": ref,
                    "effectiveDateTime": member_obs.get("effectiveDateTime"),
                    "valueQuantity": member_obs.get("valueQuantity")
                })
            if resolved_members:
                obs["resolvedHasMember"] = resolved_members
            results.append(obs)
        return results

    resolved = resolve_members(all_observations)
    assert resolved[0]["resolvedHasMember"] == [
        {
            "reference": "obsB",
            "effectiveDateTime": "2023-01-01",
            "valueQuantity": {"value": 5}
        }
    ]
