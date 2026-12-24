"""Test-only credentials required while importing Medplum clients."""

import os


os.environ["MEDPLUM_CLIENT_ID"] = "agent-backend-unit-test-client"
os.environ["MEDPLUM_CLIENT_SECRET"] = "agent-backend-unit-test-secret"
