import io
import json
import sys
import threading
import types
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest
import requests

import server


@pytest.fixture
def server_url():
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.AppHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, port = httpd.server_address
    try:
        yield f"http://{host}:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def post_json(server_url, path, body):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode("utf-8")
    request = Request(
        f"{server_url}{path}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read())


def test_analyze_endpoint_sends_clean_questions_and_returns_analysis(
    server_url, monkeypatch
):
    monkeypatch.setattr(server, "AGENT_BACKEND_URL", "http://backend.local/")
    monkeypatch.setattr(server, "AGENT_BACKEND_API_KEY", "test-api-key")
    requests_seen = []

    def fake_urlopen(request, timeout):
        requests_seen.append((request, timeout))
        return io.BytesIO(
            json.dumps({"analysis": "  Une synthèse utile.  ", "model": "test-model"}).encode()
        )

    monkeypatch.setattr(server, "urlopen", fake_urlopen)

    status, payload = post_json(
        server_url,
        "/api/analyze",
        {
            "questions": [
                {
                    "question": "Comment ça va ?",
                    "answer": "Un peu mieux.",
                    "needs": [
                        {
                            "title": "Repos",
                            "related": ["sommeil"],
                            "level": "Moyen",
                            "reason": "Je manque d’énergie.",
                        }
                    ],
                }
            ]
        },
    )

    assert status == 200
    assert payload == {"analysis": "Une synthèse utile.", "model": "test-model"}
    assert len(requests_seen) == 1
    backend_request, timeout = requests_seen[0]
    assert backend_request.full_url == (
        "http://backend.local/api/v1/mental-health/analyze"
    )
    assert backend_request.get_method() == "POST"
    assert backend_request.get_header("Authorization") == "Bearer test-api-key"
    assert timeout == 240
    assert json.loads(backend_request.data) == {
        "questions": [
            {
                "question": "Comment ça va ?",
                "answer": "Un peu mieux.",
                "needs": [
                    {
                        "title": "Repos",
                        "related": ["sommeil"],
                        "level": "Moyen",
                        "reason": "Je manque d’énergie.",
                    }
                ],
            }
        ]
    }


def test_analyze_rejects_empty_request(server_url):
    status, payload = post_json(server_url, "/api/analyze", b"")

    assert status == 400
    assert payload["error"] == "La requête est vide."


def test_analyze_rejects_oversized_request(server_url):
    status, payload = post_json(
        server_url,
        "/api/analyze",
        b"x" * (server.MAX_REQUEST_BYTES + 1),
    )

    assert status == 413
    assert "trop volumineux" in payload["error"]


@pytest.mark.parametrize(
    ("body", "expected_error"),
    [
        (b"{invalid json", "n’est pas un JSON valide"),
        ({"questions": []}, "Ajoute une réponse ou une carte"),
    ],
)
def test_analyze_rejects_invalid_or_empty_questions(server_url, body, expected_error):
    status, payload = post_json(server_url, "/api/analyze", body)

    assert status == 400
    assert expected_error in payload["error"]


def test_analyze_reports_backend_unavailable(server_url, monkeypatch):
    def fail_urlopen(request, timeout):
        raise URLError("backend offline")

    monkeypatch.setattr(server, "urlopen", fail_urlopen)
    status, payload = post_json(
        server_url,
        "/api/analyze",
        {"questions": [{"question": "Question", "answer": "Réponse"}]},
    )

    assert status == 503
    assert "Impossible de joindre agent-backend" in payload["error"]


def test_analyze_rejects_backend_response_without_analysis(server_url, monkeypatch):
    monkeypatch.setattr(
        server,
        "urlopen",
        lambda request, timeout: io.BytesIO(b'{"analysis":"  "}'),
    )
    status, payload = post_json(
        server_url,
        "/api/analyze",
        {"questions": [{"question": "Question", "answer": "Réponse"}]},
    )

    assert status == 502
    assert "n’a pas renvoyé de texte d’analyse" in payload["error"]


@pytest.fixture
def upload_modules(monkeypatch):
    token_module = types.ModuleType("libs.get_medplum_token")

    class TokenError(RuntimeError):
        pass

    token_module.TokenError = TokenError
    minio_module = types.ModuleType("libs.minio_requests")
    minio_module.upload_mental_health_json = lambda payload: None
    monkeypatch.setitem(sys.modules, "libs.get_medplum_token", token_module)
    monkeypatch.setitem(sys.modules, "libs.minio_requests", minio_module)
    return minio_module, TokenError


def test_upload_endpoint_returns_ingestion_result(server_url, upload_modules):
    minio_module, _ = upload_modules

    class FakeResponse:
        text = ""

        @staticmethod
        def json():
            return {"bucket": "raw-mental-health"}

    minio_module.upload_mental_health_json = lambda payload: FakeResponse()
    request_body = {"questions": [{"question": "Question", "answer": "Réponse"}]}

    status, payload = post_json(
        server_url, "/api/upload-mental-health", request_body
    )

    assert status == 200
    assert payload == {"ok": True, "result": {"bucket": "raw-mental-health"}}


def test_upload_endpoint_maps_network_errors_to_bad_gateway(
    server_url, upload_modules
):
    minio_module, _ = upload_modules

    def fail_upload(payload):
        raise requests.RequestException("connection refused")

    minio_module.upload_mental_health_json = fail_upload
    status, payload = post_json(
        server_url,
        "/api/upload-mental-health",
        {"questions": []},
    )

    assert status == 502
    assert "Erreur réseau" in payload["error"]


@pytest.mark.parametrize(
    ("path", "body", "expected_status"),
    [
        ("/api/unknown", {"questions": []}, 404),
        ("/api/upload-mental-health", b"not json", 400),
        ("/api/upload-mental-health", [], 400),
    ],
)
def test_post_endpoints_reject_bad_routes_or_payloads(
    server_url, path, body, expected_status
):
    status, _ = post_json(server_url, path, body)

    assert status == expected_status
