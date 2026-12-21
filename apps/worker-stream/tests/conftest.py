"""Test-only environment and auth overrides for the worker app."""

import os

import libs.security as security


os.environ["MEDPLUM_CLIENT_ID"] = "worker-stream-unit-test-client"
os.environ["MEDPLUM_CLIENT_SECRET"] = "worker-stream-unit-test-secret"


def _fake_require_scopes(scopes):
    def _dependency():
        return {"client_id": "test-client", "scopes": scopes}

    return _dependency


security.require_scopes = _fake_require_scopes
