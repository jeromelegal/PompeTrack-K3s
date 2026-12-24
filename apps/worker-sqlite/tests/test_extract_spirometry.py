import sqlite3

import pytest
import requests

import extract_spirometry as worker


def _create_spirometry_db(path):
    with sqlite3.connect(path) as connection:
        cursor = connection.cursor()
        test_columns = ", ".join(f"c{index}" for index in range(8))
        fvc_columns = ", ".join(f"c{index}" for index in range(17))
        cursor.execute(f"CREATE TABLE TEST_content ({test_columns})")
        cursor.execute(f"CREATE TABLE FVC_INFO ({fvc_columns})")

        test_row = [None] * 8
        test_row[worker.TEST_DATE_IDX] = "2026-03-14"
        test_row[worker.TEST_TIME_IDX] = "09:26:00"
        test_row[worker.TEST_ID_IDX] = "test-1"
        cursor.execute(
            f"INSERT INTO TEST_content VALUES ({','.join('?' for _ in test_row)})",
            test_row,
        )

        fvc_row = [None] * 17
        fvc_row[worker.FVC_IDX["test_id"]] = "test-1"
        expected_measurements = {
            "FVC": 3.5,
            "FEV1": 2.8,
            "FEV1_FVC": 80.0,
            "FEV6": 3.2,
            "PEF": 6.1,
            "FEF25": 4.7,
            "FEF50": 3.3,
            "FEF75": 1.2,
            "FEF2575": 2.9,
        }
        for name, value in expected_measurements.items():
            fvc_row[worker.FVC_IDX[name]] = value
        cursor.execute(
            f"INSERT INTO FVC_INFO VALUES ({','.join('?' for _ in fvc_row)})",
            fvc_row,
        )

        unmatched_test = [None] * 8
        unmatched_test[worker.TEST_DATE_IDX] = "2026-03-15"
        unmatched_test[worker.TEST_TIME_IDX] = "10:00:00"
        unmatched_test[worker.TEST_ID_IDX] = "test-without-fvc"
        cursor.execute(
            f"INSERT INTO TEST_content VALUES ({','.join('?' for _ in unmatched_test)})",
            unmatched_test,
        )

    return expected_measurements


def test_create_instance_builds_expected_payload():
    result = worker._create_instance("FEV1", "2026-03-14T09:26:00", 2.8, "L")

    assert result == {
        "name": "FEV1",
        "data": [{"qty": 2.8, "date": "2026-03-14T09:26:00"}],
        "units": "L",
    }


@pytest.mark.parametrize("content,expected", [
    (b"SQLite format 3\x00" + b"database content", True),
    (b"not a sqlite database", False),
])
def test_is_sqlite_db_checks_file_header(tmp_path, content, expected):
    path = tmp_path / "sample.db"
    path.write_bytes(content)

    assert worker.is_sqlite_db(str(path)) is expected
    assert worker.is_sqlite_db(str(tmp_path / "missing.db")) is False


def test_process_db_to_json_maps_matching_tests_and_uploads_payload(tmp_path, monkeypatch):
    db_path = tmp_path / "spirometry.db"
    expected_measurements = _create_spirometry_db(db_path)
    uploaded = []
    monkeypatch.setattr(
        worker, "upload_spirometer_file", lambda payload: uploaded.append(payload)
    )

    assert worker.process_db_to_json(str(db_path)) is True

    assert len(uploaded) == 1
    metrics = uploaded[0]["metrics"]
    assert [metric["name"] for metric in metrics] == list(expected_measurements)
    assert [metric["data"][0]["qty"] for metric in metrics] == list(
        expected_measurements.values()
    )
    assert all(
        metric["data"][0]["date"] == "2026-03-14T09:26:00"
        for metric in metrics
    )
    assert [metric["units"] for metric in metrics] == [
        "L", "L", "%", "L", "L/s", "L/s", "L/s", "L/s", "L/s"
    ]


def test_process_db_to_json_returns_false_when_upload_fails(tmp_path, monkeypatch):
    db_path = tmp_path / "spirometry.db"
    _create_spirometry_db(db_path)

    def fail_upload(payload):
        raise requests.exceptions.RequestException("ingestion unavailable")

    monkeypatch.setattr(worker, "upload_spirometer_file", fail_upload)

    assert worker.process_db_to_json(str(db_path)) is False


def test_pipeline_returns_when_raw_bucket_is_empty(monkeypatch):
    downloads = []
    monkeypatch.setattr(worker, "get_object_list", lambda bucket: [])
    monkeypatch.setattr(
        worker,
        "download_db_object_to_tmp",
        lambda *args, **kwargs: downloads.append(args),
    )

    worker.pipeline_sqlite_to_json()

    assert downloads == []


def test_pipeline_deletes_non_sqlite_file_and_object(tmp_path, monkeypatch):
    path = tmp_path / "not-a-database.db"
    path.write_bytes(b"not sqlite")
    deleted_objects = []
    monkeypatch.setattr(worker, "get_object_list", lambda bucket: ["bad-upload"])
    monkeypatch.setattr(
        worker,
        "download_db_object_to_tmp",
        lambda *args, **kwargs: str(path),
    )
    monkeypatch.setattr(
        worker,
        "delete_object_on_minio",
        lambda bucket, object_name: deleted_objects.append((bucket, object_name)),
    )

    worker.pipeline_sqlite_to_json(raw_bucket="raw-test")

    assert not path.exists()
    assert deleted_objects == [("raw-test", "bad-upload")]


def test_pipeline_moves_processed_file_and_cleans_local_copy(
    tmp_path, monkeypatch
):
    path = tmp_path / "spirometry.db"
    path.write_bytes(b"SQLite format 3\x00" + b"database content")
    moves = []
    monkeypatch.setattr(worker, "get_object_list", lambda bucket: ["good-upload"])
    monkeypatch.setattr(
        worker,
        "download_db_object_to_tmp",
        lambda *args, **kwargs: str(path),
    )
    monkeypatch.setattr(worker, "process_db_to_json", lambda db_path: True)
    monkeypatch.setattr(
        worker,
        "move_object",
        lambda **kwargs: moves.append(kwargs) or {"ok": True},
    )

    worker.pipeline_sqlite_to_json(raw_bucket="raw-test", processed_bucket="done-test")

    assert moves == [{
        "object_name": "good-upload",
        "source_bucket": "raw-test",
        "destination_bucket": "done-test",
    }]
    assert not path.exists()


def test_pipeline_keeps_local_file_when_move_fails(tmp_path, monkeypatch):
    path = tmp_path / "spirometry.db"
    path.write_bytes(b"SQLite format 3\x00" + b"database content")
    monkeypatch.setattr(worker, "get_object_list", lambda bucket: ["good-upload"])
    monkeypatch.setattr(
        worker,
        "download_db_object_to_tmp",
        lambda *args, **kwargs: str(path),
    )
    monkeypatch.setattr(worker, "process_db_to_json", lambda db_path: True)
    monkeypatch.setattr(worker, "move_object", lambda **kwargs: {"ok": False})

    worker.pipeline_sqlite_to_json()

    assert path.exists()
