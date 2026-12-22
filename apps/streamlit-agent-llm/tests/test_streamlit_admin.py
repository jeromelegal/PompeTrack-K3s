import sqlite3

import httpx
import pytest

import streamlit_admin as app


@pytest.fixture
def sqlite_db(tmp_path):
    db_path = tmp_path / "app.sqlite"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "CREATE TABLE runs (run_id TEXT PRIMARY KEY, status TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO runs (run_id, status) VALUES (?, ?)",
            [("run-1", "completed"), ("run-2", "running")],
        )
    return db_path


def test_safe_resolve_returns_path_inside_base(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    resolved = app.safe_resolve(workspace, "reports/summary.md")

    assert resolved == workspace / "reports" / "summary.md"


@pytest.mark.parametrize("relative_path", ["../outside.txt", "/tmp/outside.txt"])
def test_safe_resolve_rejects_paths_outside_base(tmp_path, relative_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    with pytest.raises(ValueError, match="Path escapes base directory"):
        app.safe_resolve(workspace, relative_path)


def test_safe_resolve_rejects_symlink_that_escapes_base(tmp_path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (workspace / "escape").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="Path escapes base directory"):
        app.safe_resolve(workspace, "escape/secret.txt")


def test_sqlite_table_names_returns_sorted_user_tables(sqlite_db):
    with sqlite3.connect(sqlite_db) as connection:
        connection.execute("CREATE TABLE trace_events (id INTEGER PRIMARY KEY)")

    assert app.sqlite_table_names(sqlite_db) == ["runs", "trace_events"]


def test_sqlite_query_returns_columns_and_parameterized_rows(sqlite_db):
    columns, rows = app.sqlite_query(
        sqlite_db,
        "SELECT run_id, status FROM runs WHERE status = ? ORDER BY run_id",
        ("completed",),
    )

    assert columns == ["run_id", "status"]
    assert rows == [("run-1", "completed")]


def test_sqlite_query_propagates_invalid_sql(sqlite_db):
    with pytest.raises(sqlite3.OperationalError):
        app.sqlite_query(sqlite_db, "SELECT missing_column FROM runs")


def test_as_table_selects_requested_keys_and_fills_missing_values():
    result = app._as_table(
        [{"label": "FEV1", "value": 2.8}, {"label": "FVC"}],
        ["label", "value", "unit"],
    )

    assert result == [
        {"label": "FEV1", "value": 2.8, "unit": None},
        {"label": "FVC", "value": None, "unit": None},
    ]


def test_render_table_passes_rows_as_dicts_to_streamlit(monkeypatch):
    calls = []
    monkeypatch.setattr(
        app.st,
        "dataframe",
        lambda data, **kwargs: calls.append((data, kwargs)),
    )

    app.render_table(["run_id", "status"], [("run-1", "completed")], height=180)

    assert calls == [
        ([{"run_id": "run-1", "status": "completed"}],
         {"width": "stretch", "height": 180})
    ]


@pytest.mark.parametrize(
    ("client_method", "request_method", "expected_timeout"),
    [
        ("get", "GET", 60.0),
        ("post", "POST", 180.0),
        ("download", "GET", 180.0),
    ],
)
def test_backend_client_uses_bearer_auth_and_configured_timeout(
    monkeypatch, client_method, request_method, expected_timeout
):
    received = []

    def handle_request(request):
        received.append(request)
        return httpx.Response(200, json={"ok": True})

    original_client = httpx.Client
    timeouts = []

    def client_factory(*, timeout):
        timeouts.append(timeout)
        return original_client(
            transport=httpx.MockTransport(handle_request), timeout=timeout
        )

    monkeypatch.setattr(app.httpx, "Client", client_factory)
    backend = app.BackendClient("http://backend.local/", "test-api-key")

    response = getattr(backend, client_method)("/endpoint")

    assert response.json() == {"ok": True}
    assert len(received) == 1
    assert received[0].method == request_method
    assert str(received[0].url) == "http://backend.local/endpoint"
    assert received[0].headers["Authorization"] == "Bearer test-api-key"
    assert timeouts == [expected_timeout]


def test_read_json_response_returns_json_body():
    request = httpx.Request("GET", "http://backend.local/health")
    response = httpx.Response(200, json={"status": "ok"}, request=request)

    assert app.read_json_response(response) == {"status": "ok"}


def test_read_json_response_raises_for_http_error():
    request = httpx.Request("GET", "http://backend.local/health")
    response = httpx.Response(503, json={"detail": "unavailable"}, request=request)

    with pytest.raises(httpx.HTTPStatusError):
        app.read_json_response(response)
